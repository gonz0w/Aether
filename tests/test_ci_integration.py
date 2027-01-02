# SPDX-License-Identifier: BSD-2-Clause
"""Check the hosted integration decision with local GitHub API fixtures."""
import json
import os
from pathlib import Path
import subprocess
import textwrap
import tempfile
import unittest
from unittest.mock import patch


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/ci.yml'
JOBS = ['Source integrity', 'Kernel models']


class IntegrationEvidence(unittest.TestCase):
    def test_routing(self):
        source = WORKFLOW.read_text()
        self.assertIn('  workflow_dispatch:', source)
        self.assertIn("if: github.event_name == 'push'", source)
        self.assertIn("  kernel-models:\n    needs: integration\n    if: >-\n"
                      "      always() && !cancelled() && (github.event_name != 'push' ||\n"
                      "      needs.integration.result != 'success' || needs.integration.outputs.verified != 'true')", source)
        self.assertEqual(source.count('PR ${{ github.event.number }} preview ${{ github.sha }}'), len(JOBS))

    def test_matching_and_incomplete_records(self):
        source = WORKFLOW.read_text()
        self.assertIn("python3 -I - <<'AUDIT'", source)
        code = textwrap.dedent(source.split("<<'AUDIT'\n", 1)[1].split('\n          AUDIT', 1)[0])
        for fault in ('none', 'delayed', 'unavailable', 'unsigned', 'parent', 'tree',
                      'missing', 'duplicate', 'skipped', 'wrong-job', 'wrong-workflow',
                      'stale-preview', 'wrong-preview', 'wrong-pr', 'truncated'):
            with self.subTest(fault=fault):
                self.check_records(code, fault)

    def check_records(self, code, fault):
        preview = 'a' * 40
        step = dict(name='PR 7 preview ' + preview, conclusion='success')
        jobs = [dict(name=name, conclusion='success', steps=[step]) for name in JOBS]
        if fault == 'missing':
            jobs.pop()
        if fault == 'duplicate':
            jobs.append(jobs[0])
        if fault == 'skipped':
            jobs[0]['conclusion'] = 'skipped'
        if fault == 'wrong-job':
            jobs[0]['name'] = 'other'
        pr = dict(merged_at='now', base={'ref': 'main'}, merge_commit_sha='new',
                  head={'sha': 'head'}, number=8 if fault == 'wrong-pr' else 7)
        run = dict(id=9, event='pull_request', conclusion='success', head_sha='head',
                   path='other' if fault == 'wrong-workflow' else '.github/workflows/ci.yml')
        records = {
            'commits/new': dict(commit=dict(verification={'verified': fault != 'unsigned'}, tree={'sha': 'tree'}),
                                parents=[dict(sha='other' if fault == 'parent' else 'old')]),
            'commits/new/pulls': [pr],
            'commits/head': dict(commit=dict(tree={'sha': 'other' if fault == 'tree' else 'tree'})),
            'actions/workflows/ci.yml/runs?event=pull_request&head_sha=head':
                dict(total_count=1, workflow_runs=[run]),
            'actions/runs/9/jobs?per_page=100':
                dict(total_count=101 if fault == 'truncated' else len(jobs), jobs=jobs),
            'git/commits/' + preview: dict(tree={'sha': 'bad' if fault == 'wrong-preview' else 'tree'},
                                          parents=[dict(sha='bad' if fault == 'stale-preview' else 'old'),
                                                   dict(sha='head')]),
        }
        attempts = []

        def respond(args, timeout):
            self.assertEqual(args[:2], ['gh', 'api'])
            path = args[2].removeprefix('repos/fixture/')
            if path == 'commits/new':
                attempts.append(path)
                if fault == 'unavailable' or (fault == 'delayed' and len(attempts) == 1):
                    raise subprocess.TimeoutExpired(args, timeout)
            return json.dumps(records[path])

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'result'
            with patch.dict(os.environ, GITHUB_REPOSITORY='fixture', GITHUB_SHA='new',
                            BEFORE='old', GITHUB_OUTPUT=str(target)), \
                patch.object(subprocess, 'check_output', respond), patch('time.sleep') as sleep:
                exec(compile(code, '<audit>', 'exec'), {})
            output = target.read_text().splitlines()
        self.assertEqual(output, ['verified=true' if fault in ('none', 'delayed') else 'verified=false'])
        self.assertEqual(sleep.call_count, {'none': 0, 'delayed': 1}.get(fault, 2))


if __name__ == '__main__':
    unittest.main()
