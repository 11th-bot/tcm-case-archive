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

import config

# 索引结构：与 sql/schema.sql 的 cases 表字段一一对应
INDEX_MAPPING = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
    },
    "mappings": {
        "properties": {
            "id":         {"type": "keyword"},
            "title":      {"type": "text", "analyzer": "ik_max_word"},
            # physician / syndrome / source 既是筛选用的精确值（keyword 主字段），
            # 又要能被检索框搜到（"张仲景"搜不到等于没做检索），
            # 所以各带一个分词子字段 .text —— keyword 本身不分词，搜 "仲景" 永远不会命中
            "physician":  {"type": "keyword",
                           "fields": {"text": {"type": "text", "analyzer": "ik_max_word"}}},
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


def recreate_index(index=None):
    """删掉旧索引并按 INDEX_MAPPING 重建。

    注意：这一步会连同数据一起删掉，调用方必须在之后完成 bulk 写入。
    """
    index = index or config.INDEX_NAME
    es = get_es()
    if es.indices.exists(index=index):
        es.indices.delete(index=index)
    es.indices.create(index=index, body=INDEX_MAPPING)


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
