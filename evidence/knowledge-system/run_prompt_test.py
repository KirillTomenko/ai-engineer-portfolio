"""Isolated historical prompt test. Dry run by default; no retrieval or server postprocessing."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', choices=['before', 'after'], default='before')
    parser.add_argument('--live', action='store_true', help='Explicitly enable up to five potentially billable requests')
    parser.add_argument('--out', type=Path, help='New output JSON path (must not exist)')
    parser.add_argument('--env-file', type=Path, help='Optional existing local .env; requires python-dotenv')
    args = parser.parse_args()
    if args.env_file is not None:
        if not args.env_file.is_file():
            parser.error('Local .env file not found')
        try:
            from dotenv import load_dotenv
        except ImportError:
            parser.error('Use the project Python environment with python-dotenv, or set environment variables locally')
        load_dotenv(args.env_file, override=False)
    model = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')
    base = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    key = os.environ.get('OPENAI_API_KEY', '')
    if args.live and not key:
        parser.error('Set OPENAI_API_KEY locally first; never send it in chat.')
    # Local users supply their trusted provider URL, not a URL found in the test corpus.
    if args.live and not base.startswith('https://'):
        parser.error('HTTPS provider URL required.')
    now = dt.datetime.now(dt.timezone.utc)
    out = args.out or ROOT / f'{args.version}-{now:%Y%m%dT%H%M%S%fZ}.json'
    prompt = (ROOT / f'prompt-{args.version}.txt').read_text(encoding='utf-8')
    cases = json.loads((ROOT / 'cases.json').read_text(encoding='utf-8'))
    report = {'started_at': now.isoformat(), 'mode': 'live' if args.live else 'dry_run',
              'version': args.version, 'model_requested': model, 'provider_host': urlsplit(base).hostname, 'temperature': 0.0,
              'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
              'cases_sha256': hashlib.sha256((ROOT / 'cases.json').read_bytes()).hexdigest(),
              'scope': 'fixed manually selected nonempty snippets; raw LLM only; no retrieval, no API application validation',
              'runs': []}
    # Exclusive create, checkpoint after each call, avoid overwriting evidence.
    with out.open('x', encoding='utf-8') as f:
        def save():
            f.seek(0)
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.truncate()
            f.flush()
        save()
        for case in cases:
            snippets = '\n\n'.join(f"[snippet_id={s['id']}] (from document: {s['document_title']})\n{s['snippet_text']}" for s in case['snippets'])
            user_prompt = f"Question: {case['question']}\n\nAvailable snippets:\n{snippets}"
            payload = {'model': model, 'temperature': 0.0, 'response_format': {'type': 'json_object'},
                       'messages': [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': user_prompt}]}
            for i in range(1, case['repeat']+1):
                run = {'id': case['id'], 'attempt': i, 'expected': case['expected'], 'request': payload,
                       'status': 'not_run', 'actual_response': None, 'parsed_response': None, 'manual_verdict': None}
                report['runs'].append(run)
                save()
                if not args.live:
                    continue
                request = urllib.request.Request(base + '/chat/completions', data=json.dumps(payload).encode('utf-8'),
                                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key}, method='POST')
                try:
                    with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
                        result = json.load(response)
                    choice = result['choices'][0]
                    run.update(status='received', actual_response=choice['message']['content'],
                               model_returned=result.get('model'), finish_reason=choice.get('finish_reason'),
                               response_id=result.get('id'), usage=result.get('usage'))
                    try:
                        run['parsed_response'] = json.loads(run['actual_response'])
                    except (ValueError, TypeError):
                        run['status'] = 'invalid_json'
                except urllib.error.HTTPError as e:
                    run.update(status='http_error', http_status=e.code)
                except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
                    run.update(status='request_error', error_type=type(e).__name__)
                save()
                print(f"{case['id']} #{i}: {run['status']}")
                if run['status'] in ('http_error', 'request_error'):
                    report['stopped_on_error'] = True
                    save()
                    print(f'Stopped; no automatic retries. Report: {out}')
                    return 2
        report['finished_at'] = dt.datetime.now(dt.timezone.utc).isoformat()
        save()
    print(f'{len(report["runs"])} records; mode={report["mode"]}; report: {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
