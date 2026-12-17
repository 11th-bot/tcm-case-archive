# -*- coding: utf-8 -*-
"""Elasticsearch 客户端与索引定义。

设计要点（都是踩过的坑）：
1. 索引 mapping 必须定义成常量。只在代码里"使用"而不"定义"，同步时必然 NameError，
   而那时旧索引已经被删掉了 —— 数据直接没了。
2. 单机环境 number_of_replicas 必须写 0。写 1 时 ES 认为副本要放到"另一台节点"上，
   永远分配不了，索引会一直是 yellow。
3. 索引名统一用 config.INDEX_NAME，不要在别处硬编码字符串。
"""
import json
import os
import time

from elasticsearch import Elasticsearch, helpers
from elasticsearch.exceptions import NotFoundError

import config

# 索引结构：与 sql/schema.sql 的 cases 表字段一一对应
INDEX_MAPPING = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
        # “张仲景”在 ik_max_word 下是一个整词，用户只输“仲景”命中不了；
        # 再定义一套按 2 字滑窗切的 ngram 分词，挂在 physician.ngram 上兜住部分人名
        "analysis": {
            "tokenizer": {
                "tcm_ngram": {
                    "type": "ngram",
                    "min_gram": 2,
                    "max_gram": 2,
                    "token_chars": ["letter", "digit"],
                }
            },
            "analyzer": {
                "tcm_ngram_analyzer": {"type": "custom", "tokenizer": "tcm_ngram"}
            },
        },
    },
    "mappings": {
        "properties": {
            "id":         {"type": "keyword"},
            "title":      {"type": "text", "analyzer": "ik_max_word"},
            # physician / syndrome / source 既是筛选用的精确值（keyword 主字段），
            # 又要能被检索框搜到（"张仲景"搜不到等于没做检索），
            # 所以各带一个分词子字段 .text —— keyword 本身不分词，搜 "仲景" 永远不会命中；
            # physician 再多挂一个 ngram 子字段，让“仲景”→“张仲景”也能命中
            "physician":  {"type": "keyword",
                           "fields": {
                               "text": {"type": "text", "analyzer": "ik_max_word"},
                               "ngram": {"type": "text", "analyzer": "tcm_ngram_analyzer"},
                           }},
            "dynasty":    {"type": "keyword"},
            "category":   {"type": "keyword"},
            "syndrome":   {"type": "keyword",
                           "fields": {"text": {"type": "text", "analyzer": "ik_max_word"}}},
            "source":     {"type": "keyword",
                           "fields": {"text": {"type": "text", "analyzer": "ik_max_word"}}},
            "content":    {"type": "text", "analyzer": "ik_max_word"},
            # MySQL 的 DATETIME 是 "2026-12-14 09:00:00"，ES 默认只认 ISO8601（带 T），
            # 不显式声明 format 会报 mapper_parsing_exception，整批文档写入失败
            "created_at": {
                "type": "date",
                "format": "yyyy-MM-dd HH:mm:ss||strict_date_optional_time||epoch_millis",
            },
        }
    },
}

_client = None
_last_ok = None
_last_at = 0.0


def get_es():
    """懒加载单例。连接本身是懒的，创建对象不会立刻握手。"""
    global _client
    if _client is None:
        _client = Elasticsearch(
            config.ES_HOSTS,
            timeout=config.ES_TIMEOUT,
            max_retries=0,
            retry_on_timeout=False,
        )
    return _client


def ping(force=False, ttl=5.0):
    """ES 是否可连。

    force=True 绕过缓存 —— 健康检查接口必须用 force=True。
    其余调用缓存 ttl 秒：ES 不可用时每次探测要等 3 秒超时，
    不缓存的话每条搜索请求都会被拖慢；缓存太久又会导致"ES 起了但页面还显示未连接"。
    """
    global _last_ok, _last_at
    now = time.time()
    if not force and _last_ok is not None and (now - _last_at) < ttl:
        return _last_ok
    try:
        _last_ok = bool(get_es().ping())
    except Exception:
        _last_ok = False
    _last_at = time.time()
    return _last_ok


def index_exists(index=None):
    return get_es().indices.exists(index=index or config.INDEX_NAME)


def staging_create():
    """按 INDEX_MAPPING 新建一个临时索引，返回索引名。

    重建索引改成「先写临时索引，全部成功后再切换别名」，不再先删旧索引：
    以前 bulk 中途失败时旧索引已经删掉，检索直接变空。
    """
    name = "%s__staging_%s" % (config.INDEX_NAME, time.strftime("%Y%m%d%H%M%S"))
    get_es().indices.create(index=name, body=INDEX_MAPPING)
    return name


def staging_drop(name):
    """删除临时索引，失败不抛（只是清理现场）。"""
    try:
        es = get_es()
        if es.indices.exists(index=name):
            es.indices.delete(index=name)
    except Exception:
        pass


def promote_staging(staging, alias=None):
    """把临时索引转正：让它接管 config.INDEX_NAME 这个别名，旧索引删掉。

    检索和单条写入都走别名，所以切换后调用方无感知。
    兼容老数据：如果当前是直接叫 tcm_cases 的实体索引（没有别名），先删掉它再挂别名——
    ES 不允许别名和实体索引同名。
    """
    alias = alias or config.INDEX_NAME
    es = get_es()
    old = []
    if es.indices.exists_alias(name=alias):
        old = list(es.indices.get_alias(name=alias).keys())
    elif es.indices.exists(index=alias):
        old = [alias]
    for name in old:
        if name != staging:
            es.indices.delete(index=name)
    es.indices.put_alias(index=staging, name=alias)


def index_doc(doc, index=None):
    """写入/覆盖单条文档。索引还没建时返回 False，交给「重建索引」处理。

    不能让它自动建索引：动态 mapping 会把 physician 建成 text、created_at 建成 date 默认格式，
    和 INDEX_MAPPING 不一致，之后再重建反而要排错。
    """
    index = index or config.INDEX_NAME
    es = get_es()
    if not es.indices.exists(index=index):
        return False
    es.index(index=index, id=doc["id"], body=doc, refresh=True)
    return True


def delete_doc(doc_id, index=None):
    """删除单条文档；索引里本来就没有也算成功（幂等）。"""
    index = index or config.INDEX_NAME
    es = get_es()
    if not es.indices.exists(index=index):
        return False
    try:
        es.delete(index=index, id=doc_id, refresh=True)
    except NotFoundError:
        pass
    return True


def load_seed():
    """读取种子数据 JSON，返回 list[dict]。"""
    with open(config.DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def bulk_index(docs, index=None):
    """批量写入，返回 (成功条数, 失败条数)。

    _id 用业务 id，重复执行是覆盖而不是新增，天然幂等。
    raise_on_error=False：单条格式错误不中断整批，但必须自己看返回的失败数，
    否则错误会被静默吞掉。
    """
    index = index or config.INDEX_NAME

    def actions():
        for d in docs:
            yield {
                "_index": index,
                "_id": d["id"],
                "_source": d,
            }

    ok, failed = helpers.bulk(
        get_es(), actions(), refresh=False, raise_on_error=False
    )
    return ok, len(failed) if isinstance(failed, list) else failed
