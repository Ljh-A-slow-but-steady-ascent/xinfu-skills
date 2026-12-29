from __future__ import annotations

import sys
import time

import pytest

from backend.app.services.rag.retriever import BM25Index, LocalRagRetriever, _canonical_source


def test_bm25_uses_idf_and_length_normalization():
    index = BM25Index([
        ['common', 'rare'],
        ['common'] * 20 + ['rare'],
        ['common', 'other'],
    ])
    rare = index.score('rare')
    assert rare[0] > rare[1] > rare[2] == 0
    assert index.idf['rare'] > index.idf['common']


def test_search_candidates_are_not_evidence_verdicts(monkeypatch):
    retriever = LocalRagRetriever()
    results = retriever.search('北京天气变化怎么预测')
    assert results  # An accidental word overlap remains a candidate, not truth.
    assert all(item['evidence_status'] == '待核验' for item in results)
    assert max(item['score'] for item in results) < 0.5
    assert all(item['retrieval_backend'] == '本地文档 BM25' for item in results)
    assert retriever.search('qzxvjkfoobar') == []


def test_sources_and_chunk_ids_are_unique(monkeypatch):
    retriever = LocalRagRetriever()
    assert len(retriever.by_id) == len(retriever.documents)
    melanoma_pages = {doc['document_id'] for doc in retriever.documents
                      if str(doc['document_id']).startswith('GUIDE_AAD_MELANOMA')}
    assert len(melanoma_pages) == 2
    assert 'GUIDE_AAD_MELANOMA' in melanoma_pages
    results = retriever.search_many(['nevus', 'melanoma', '转诊'], top_k=12)
    assert len({item['canonical_source'] for item in results}) == len(results)
    assert any(item['source_kind'] == 'guideline_summary' and item['authoritative'] for item in results)
    assert all(not item['authoritative'] for item in results if item['source_kind'] == 'local_rule')
    assert _canonical_source('http://www.aad.org/page/?utm_source=test#x', '') == 'https://aad.org/page'
    assert _canonical_source('https://aad.org/page?id=7&utm_source=x', '') == 'https://aad.org/page?id=7'


def test_read_includes_only_same_file_neighbors(monkeypatch):
    retriever = LocalRagRetriever()
    results = retriever.read(['GUIDE_AAD_MELANOMA#C02', 'unknown'])
    assert len(results) == 3
    assert {item['id'] for item in results} == {
        'GUIDE_AAD_MELANOMA#C01', 'GUIDE_AAD_MELANOMA#C02', 'GUIDE_AAD_MELANOMA#C03',
    }
    assert [item['id'] for item in results if not item['is_neighbor']] == ['GUIDE_AAD_MELANOMA#C02']
    assert all(item['content'] and item['citation'] for item in results)
    assert len(retriever.read(['GUIDE_AAD_MELANOMA#C02'], include_neighbors=False)) == 1
    assert retriever.read(['unknown']) == []
