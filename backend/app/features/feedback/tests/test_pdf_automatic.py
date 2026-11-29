from pathlib import Path
from types import SimpleNamespace
import pytest
from app.features.feedback import pdf_automatic
from app.features.feedback.parsing import FileUnreadable
from app.infrastructure.llm.usage import UsageContext

FIXTURES = Path(__file__).parent / 'fixtures'


def test_grouped_pdf_preserves_source_and_validates_model_ranges(monkeypatch):
    monkeypatch.setenv('PDF_EXPERIMENT_KEY', 'test')
    monkeypatch.setenv('PDF_EXPERIMENT_ENDPOINT', 'https://example.test')
    monkeypatch.setattr(pdf_automatic, 'emit', lambda _: None)
    calls = []
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {'status': 'completed', 'usage': {}, 'output': [
                {'content': [{'type': 'output_text', 'text': '{"ranges":[[1,1],[2,2],[3,3]]}'}]}]}
    def post(*args, **kwargs):
        calls.append(kwargs['json'])
        return Response()
    monkeypatch.setattr(pdf_automatic.httpx, 'post', post)
    result = pdf_automatic.parse_automatic((FIXTURES / 'mock_feedback.pdf').read_bytes(),
        context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)
    assert result == [
        'The new dashboard layout is wonderful and feels much faster on my laptop.',
        'However the export button keeps failing on Safari with a generic error message.',
        'I would love to see better keyboard shortcuts for the comment review queue.',
    ]
    assert len(calls) == 1


def test_scan_is_rejected_without_model_call(monkeypatch):
    def unexpected(*args, **kwargs): pytest.fail('A scanned page must not reach the model')
    monkeypatch.setattr(pdf_automatic.httpx, 'post', unexpected)
    with pytest.raises(FileUnreadable, match='images'):
        pdf_automatic.parse_automatic((FIXTURES / 'mock_feedback_scanned.pdf').read_bytes(),
            context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)


@pytest.mark.parametrize('ranges', [[], [[1, 1], [3, 3]], [[1, 2], [2, 3]], [[True, 3]]])
def test_invalid_ranges_rejected(ranges):
    with pytest.raises(ValueError): pdf_automatic._ranges(ranges, 3)


def test_staging_upload_uses_automatic_parser(client, project_setup, monkeypatch):
    from app.features.feedback import service
    from app.features.identity.tests.fixtures import auth_headers
    settings = service.get_settings().model_copy(update={'environment': 'staging'})
    monkeypatch.setattr(service, 'get_settings', lambda: settings)
    seen = []
    def parse(content, *, context, budget_check):
        seen.append(context.task_type)
        return ['One complete review.', 'A second review.']
    monkeypatch.setattr(pdf_automatic, 'parse_automatic', parse)
    response = client.post(f'{project_setup.url}/feedback-uploads', headers=auth_headers(project_setup.owner),
        files={'file': ('feedback.pdf', b'%PDF test', 'application/pdf')})
    assert response.status_code == 201, response.text
    assert response.json()['itemCount'] == 2
    assert seen == ['pdf_segmentation']


@pytest.mark.parametrize('fixture', ['mock_feedback_encrypted.pdf', 'mock_feedback_scanned.pdf'])
def test_unreadable_pdf_fails_closed(fixture):
    with pytest.raises(FileUnreadable):
        pdf_automatic.parse_automatic((FIXTURES / fixture).read_bytes(),
            context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)


def test_experiment_disallowed_in_production(monkeypatch):
    monkeypatch.setattr(pdf_automatic, 'get_settings', lambda: SimpleNamespace(environment='production'))
    with pytest.raises(FileUnreadable, match='restricted'):
        pdf_automatic.parse_automatic(b'', context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)


def test_invalid_model_output_does_not_produce_feedback(monkeypatch):
    monkeypatch.setenv('PDF_EXPERIMENT_KEY', 'test')
    monkeypatch.setenv('PDF_EXPERIMENT_ENDPOINT', 'https://example.test')
    monkeypatch.setattr(pdf_automatic, 'emit', lambda _: None)
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {'status': 'completed', 'usage': {}, 'output': [
                {'content': [{'type': 'output_text', 'text': '{"ranges":[[1,3]]}'}]}]}
    monkeypatch.setattr(pdf_automatic.httpx, 'post', lambda *a, **kw: Response())
    with pytest.raises(FileUnreadable, match='boundaries'):
        pdf_automatic.parse_automatic((FIXTURES / 'mock_feedback.pdf').read_bytes(),
            context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)


def test_incomplete_model_response_fails_closed(monkeypatch):
    monkeypatch.setenv('PDF_EXPERIMENT_KEY', 'test')
    monkeypatch.setenv('PDF_EXPERIMENT_ENDPOINT', 'https://example.test')
    monkeypatch.setattr(pdf_automatic, 'emit', lambda _: None)
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'status': 'incomplete', 'usage': {}}
    monkeypatch.setattr(pdf_automatic.httpx, 'post', lambda *a, **kw: Response())
    with pytest.raises(FileUnreadable, match='no feedback items were saved'):
        pdf_automatic.parse_automatic((FIXTURES / 'mock_feedback.pdf').read_bytes(),
            context=UsageContext('pdf_segmentation'), budget_check=lambda _: None)
