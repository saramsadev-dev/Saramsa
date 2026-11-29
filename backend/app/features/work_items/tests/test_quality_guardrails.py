import uuid

from app.features.work_items.generation.guardrails import conflicting_entities, validate_and_merge
from app.features.work_items.generation.evidence_review import review_evidence
from app.features.work_items.generation.merge import semantic_merge
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem
from app.features.work_items.schemas import GenerationReport


def proposal(title, refs):
    return ProposedItem(title=title, type='bug', category='ux', severity='moderate', evidence_refs=refs,
                        description='Reported issue', acceptance_criteria='Review', business_value='', theme='fit')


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


def test_citation_review_strips_only_grounded_mismatches():
    records = {'C1': EvidenceRecord('C1', uuid.uuid4(), 'The filter is fast', {}),
               'C2': EvidenceRecord('C2', uuid.uuid4(), 'The chart freezes', {})}
    item = proposal('Fix chart freezes', ['C1', 'C2'])
    review = {'items': [{'id': 0, 'assessment': 'needs_review', 'unrelated': [
        {'ref': 'C1', 'quote': 'The filter is fast'}, {'ref': 'C2', 'quote': 'invented feedback'},
        None, {'ref': 'C404', 'quote': 'The filter is fast'}]}]}
    result = review_evidence([item], records, lambda _: review)
    assert result['unrelated_citations_removed'] == 1
    assert item.evidence_refs == ['C2']


def test_large_backlog_is_compared_in_bounded_merge_batches():
    items = [proposal(f'Fix issue {i}', [f'C{i}']) for i in range(140)]
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        return {'merge_groups': []}

    kept, history = semantic_merge(items, llm)
    assert kept == items and history == []
    assert len(prompts) == 3
    assert max(prompt.count(' | feature=') for prompt in prompts) <= 64


def test_shared_citations_across_merge_batches_get_confirmation():
    items = [proposal(f'Fix issue {i}', [f'C{i}']) for i in range(65)]
    items[64] = proposal('Repair issue zero', ['C0'])

    def llm(prompt):
        if 'Fix issue 0 |' in prompt and 'Repair issue zero |' in prompt:
            return {'merge_groups': [[0, 1]]}
        return {'merge_groups': []}

    kept, history = semantic_merge(items, llm)
    assert len(kept) == 64
    assert len(history) == 1
    assert sum('C0' in item.evidence_refs for item in kept) == 1


def test_same_title_and_source_collapse_across_types_and_feature_keys():
    a = proposal("Reduce itinerary loading delays", ["C1"])
    b = proposal("Reduce itinerary loading delays", ["C1"])
    b.type, b.theme = "improvement", "organization"
    b.evidence_refs = ["C2"]
    c = proposal("Allow offline itinerary access", ["C1"])
    records = {"C1": EvidenceRecord("C1", uuid.uuid4(), "The itinerary loads slowly and I need offline access.", {})}
    records["C2"] = EvidenceRecord("C2", uuid.uuid4(), records["C1"].text, {})
    items, report = validate_and_merge([a, b, c], records)
    assert {item.title for item in items} == {a.title, c.title}
    assert len(items) == 2 and len(report["merged_pairs"]) == 1


def test_final_merge_compares_normalized_titles_across_types_and_features_on_disjoint_sources():
    from app.features.work_items.generation.merge import consolidate_matching_titles

    a = proposal("Prevent interruptions during checkout", ["C1"])
    b = proposal("Prevent interruptions  during CHECKOUT.", ["C2"])
    b.type, b.theme = "improvement", "checkout"
    a.acceptance_criteria = "- Checkout can finish."
    b.acceptance_criteria = "1. Checkout can finish.\n2. Dismissal retains progress."
    untouched = proposal("Show order history", ["C3"])
    records = {ref: EvidenceRecord(ref, uuid.uuid4(), body, {}) for ref, body in [
        ("C1", "Popup blocks checkout"), ("C2", "Dismissed an interrupting popup while paying"),
        ("C3", "Where is my order history?")]}
    prompts = []

    def judge(prompt):
        prompts.append(prompt)
        assert "order history" not in prompt.lower()
        return {"merge_groups": [[0, 1]]}

    items, log = consolidate_matching_titles([a, untouched, b], judge, records)
    assert len(prompts) == 2 and len(log) == 1
    assert len(items) == 2 and untouched in items
    assert set(items[0].evidence_refs) == {"C1", "C2"}
    assert items[0].acceptance_criteria.count("Checkout can finish") == 1
    assert "Dismissal retains progress" in items[0].acceptance_criteria


def test_final_merge_keeps_generic_titles_with_different_actions_and_conflicting_entities():
    from app.features.work_items.generation.merge import consolidate_matching_titles

    a, b = proposal("Fix product issue", ["C1"]), proposal("Fix product issue", ["C2"])
    a.description, b.description = "Correct rounding on invoices", "Restore archived photos"
    records = {"C1": EvidenceRecord("C1", uuid.uuid4(), a.description, {}),
               "C2": EvidenceRecord("C2", uuid.uuid4(), b.description, {})}
    replies = iter([{"merge_groups": [[0, 1]]}, {"merge_groups": []}])
    kept, log = consolidate_matching_titles([a, b], lambda _: next(replies), records)
    assert kept == [a, b] and log == []
    records["C1"].metadata["product_id"] = "A"
    records["C2"].metadata["product_id"] = "B"
    kept, log = consolidate_matching_titles([a, b], lambda _: {"merge_groups": [[0, 1]]}, records)
    assert kept == [a, b] and log == []
