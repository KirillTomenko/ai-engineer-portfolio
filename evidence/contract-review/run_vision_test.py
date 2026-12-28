"""One image-only document extraction request. Dry run by default."""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, default=ROOT / 'contract-sample.png')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--model', help='Optional provider model override')
    parser.add_argument('--live', action='store_true', help='Enable one potentially billable request')
    parser.add_argument('--out', type=Path, help='New report path; must not exist')
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():
            parser.error('Local .env file not found')
        try:
            from dotenv import load_dotenv
        except ImportError:
            parser.error('Use the existing project environment with python-dotenv or set env variables locally')
        load_dotenv(args.env_file, override=False)
    model = args.model or os.getenv('OPENAI_MODEL') or 'gpt-4o-mini'
    base = os.getenv('OPENAI_BASE_URL', '').rstrip('/')
    key = os.getenv('OPENAI_API_KEY', '')
    url = urlsplit(base)
    if args.live and (not key or url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment):
        parser.error('Set OPENAI_API_KEY and trusted HTTPS OPENAI_BASE_URL locally; never share secrets')
    data = args.image.read_bytes()
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif data.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    else:
        parser.error('Expected a PNG or JPEG file')
    if len(data) > 10 * 1024 * 1024:
        parser.error('Image exceeds local test limit of 10 MiB')
    prompt = (ROOT / 'vision-prompt.txt').read_text(encoding='utf-8')
    now = dt.datetime.now(dt.timezone.utc)
    out = args.out or ROOT / f'vision-{now:%Y%m%dT%H%M%S%fZ}.json'
    report = {
        'started_at': now.isoformat(), 'mode': 'live' if args.live else 'dry_run',
        'status': 'not_run', 'model_requested': model, 'provider_host': url.hostname,
        'temperature': 0.0, 'response_format': {'type': 'json_object'},
        'image': {'filename': args.image.name, 'mime': mime, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()},
        'prompt_sha256': hashlib.sha256(prompt.encode('utf-8')).hexdigest(),
        'system_prompt': prompt,
        'scope': 'one image only; no OCR text, reference answers, other pages or tools sent to model',
        'actual_response': None, 'parsed_response': None, 'usage': None, 'manual_verdict': None
    }
    with out.open('x', encoding='utf-8') as f:
        def save():
            f.seek(0)
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.truncate()
            f.flush()
        save()
        if args.live:
            payload = {'model': model, 'temperature': 0.0, 'response_format': {'type': 'json_object'},
                       'messages': [{'role': 'system', 'content': prompt},
                                    {'role': 'user', 'content': [
                                        {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(data).decode('ascii'), 'detail': 'high'}}]}]}
            req = urllib.request.Request(base + '/chat/completions', data=json.dumps(payload).encode('utf-8'),
                                         headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key}, method='POST')
            try:
                with urllib.request.build_opener(NoRedirect()).open(req, timeout=90) as response:
                    result = json.load(response)
                choice = result['choices'][0]
                report.update(status='received', actual_response=choice['message']['content'],
                              model_returned=result.get('model'), finish_reason=choice.get('finish_reason'),
                              response_id=result.get('id'), usage=result.get('usage'))
                try:
                    report['parsed_response'] = json.loads(report['actual_response'])
                except (ValueError, TypeError):
                    report['status'] = 'invalid_json'
            except urllib.error.HTTPError as e:
                report.update(status='http_error', http_status=e.code)
            except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
                report.update(status='request_error', error_type=type(e).__name__)
        report['finished_at'] = dt.datetime.now(dt.timezone.utc).isoformat()
        save()
    print(f"mode={report['mode']}; status={report['status']}; report={out}")
    return 0 if report['status'] in ('received', 'not_run') else 2


if __name__ == '__main__':
    raise SystemExit(main())
