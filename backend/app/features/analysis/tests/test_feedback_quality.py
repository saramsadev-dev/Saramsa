import uuid

from app.features.analysis.aggregation import Record, aggregate, feedback_word_counts, finish_keywords
from app.features.analysis.classification import normalize_sentiment
from app.features.product_features import ProductFeature


def record(text, sentiment, features=(), sentiments=None):
    return Record(uuid.uuid4(), text, {}, sentiment, features, sentiments or {})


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


