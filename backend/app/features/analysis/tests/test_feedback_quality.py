import uuid

from app.features.analysis.aggregation import Record, aggregate, feedback_word_counts, finish_keywords
from app.features.analysis.classification import Classifier, normalize_sentiment
from app.features.product_features import ProductFeature
from app.features.work_items.generation.guardrails import conflicting_entities, validate_and_merge
from app.features.work_items.generation.evidence_review import review_evidence
from app.features.work_items.generation.merge import semantic_merge
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem
from app.features.work_items.schemas import GenerationReport


def record(text, sentiment, features=(), sentiments=None):
    return Record(uuid.uuid4(), text, {}, sentiment, features, sentiments or {})


def proposal(title, refs):
    return ProposedItem(title=title, type='bug', category='ux', severity='moderate', evidence_refs=refs,
                        description='Reported issue', acceptance_criteria='Review', business_value='', theme='fit')


def test_mixed_and_none_are_distinct_in_totals_and_features():
    feature = ProductFeature(key='fit', name='Fit', description='Fit', keywords=[])
    rows = [record('Fits well but the fabric irritates', 'mixed', ('fit',), {'fit': 'mixed'}),
            record('Does this fit?', 'none', ('fit',), {'fit': 'none'}),
            record('Too tight', 'negative', ('fit',), {'fit': 'negative'})]
    result = aggregate([feature], rows, items_total=3, failed=0)
    assert {key: result['totals'][key] for key in ('positive', 'negative', 'neutral', 'mixed', 'none')} == {
        'positive': 0, 'negative': 1, 'neutral': 0, 'mixed': 1, 'none': 1}
    assert result['features'][0]['sentiment_counts']['mixed'] == 1
    assert result['features'][0]['sentiment_counts']['none'] == 1
    assert normalize_sentiment('mixed') == 'mixed'


def test_cloud_counts_distinct_records_by_overall_sentiment_not_feature_majority():
    rows = [record('smooth smooth checkout', 'positive'), record('smooth purchase', 'positive'),
            record('checkout fails fails', 'negative'), record('checkout fine but fails', 'mixed')]
    counts = feedback_word_counts(rows)
    assert next(x['count'] for x in counts['positive'] if x['text'] == 'smooth') == 2
    assert next(x['count'] for x in counts['negative'] if x['text'] == 'fails') == 1
    assert not any(x['text'] == 'fails' for x in counts['positive'])
    result = aggregate([], rows, items_total=4, failed=0)
    result['features'] = [{'sentiment': {'positive': 99, 'negative': 1}, 'keywords': ['fails']}]
    finish_keywords(result)
    assert 'fails' not in result['positive_keywords']
    assert 'fails' in result['negative_keywords']


def test_merge_requires_independent_confirmation_and_entity_compatibility():
    a, b = proposal('Fix checkout failures', ['C1']), proposal('Fix checkout failures', ['C2'])
    records = {'C1': EvidenceRecord('C1', uuid.uuid4(), 'broken checkout', {'product_id': 'one'}),
               'C2': EvidenceRecord('C2', uuid.uuid4(), 'broken checkout', {'product_id': 'two'})}
    assert conflicting_entities(['C1', 'C2'], records)
    merged, _ = semantic_merge([a, b], lambda _: {'merge_groups': [[0, 1]]}, records)
    assert len(merged) == 2
    replies = iter([{'merge_groups': [[0, 1]]}, {'merge_groups': []}])
    merged, _ = semantic_merge([a, b], lambda _: next(replies))
    assert len(merged) == 2
    item = proposal('Investigate checkout', ['C1', 'C2'])
    generated, report = validate_and_merge([item], records)
    assert report['flagged_conflicting_entities'] == 1
    assert 'Review scope' in generated[0].description
    assert len(generated[0].evidence) == 2


def test_unverified_work_items_are_retained_and_contradictory_claims_are_flagged():
    records = {'C1': EvidenceRecord('C1', uuid.uuid4(), 'The button is slow', {})}
    drafts = [proposal('Fix the slow button', ['C1']), proposal('Repair billing', ['C1'])]
    result = review_evidence(drafts, records, lambda _: {'items': [
        {'id': 0, 'assessment': 'supported'}, {'id': 1, 'assessment': 'needs_review'}]})
    assert result == {'needs_review': 1, 'unreviewed': 0}
    assert drafts[1].description.startswith('Review evidence:')
    assert drafts[1].evidence_refs == ['C1']
    assert review_evidence(drafts, records, lambda _: {})['unreviewed'] == 2
    report = GenerationReport.model_validate({'evidence_review': result, 'flagged_conflicting_entities': 1})
    assert report.model_dump(by_alias=True)['evidenceReview']['needs_review'] == 1
    assert report.model_dump(by_alias=True)['flaggedConflictingEntities'] == 1


def test_evidence_review_handles_malformed_duplicates_exceptions_and_large_input():
    records = {'C1': EvidenceRecord('C1', uuid.uuid4(), 'The button is slow', {})}
    item = proposal('Fix the slow button', ['C1'])
    response = {'items': [None, {'id': '0', 'assessment': 'supported'},
                          {'id': 0, 'assessment': 'supported'}, {'id': 0, 'assessment': 'supported'}]}
    assert review_evidence([item], records, lambda _: response) == {'needs_review': 0, 'unreviewed': 1}
    assert 'automated check did not complete' in item.description
    def fail(_):
        raise RuntimeError('unavailable')
    assert review_evidence([proposal('Fix button', ['C1'])], records, fail)['unreviewed'] == 1
    long_records = {'C1': EvidenceRecord('C1', uuid.uuid4(), 'x' * 160_000, {})}
    assert review_evidence([proposal('Fix button', ['C1'])], long_records, fail)['unreviewed'] == 1


def test_merge_keeps_uncertain_and_malformed_groups_separate():
    items = [proposal('Fix checkout failure', ['C1']), proposal('Fix payment failure', ['C2'])]
    responses = iter([{'merge_groups': [[0, 1], ['invalid', 1]]}, {'merge_groups': [[0, 1]]}])
    merged, log = semantic_merge(items, lambda _: next(responses))
    assert len(merged) == 1 and len(log) == 1
    assert set(merged[0].evidence_refs) == {'C1', 'C2'}
    def fail(_):
        raise RuntimeError('unavailable')
    merged, log = semantic_merge(items, fail)
    assert len(merged) == 2 and not log
