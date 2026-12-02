"""Static checks of skills/status/assets/dashboard.html and its fit with the data refresh.py writes."""

from collections import Counter
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "skills/status/assets/dashboard.html"
FIXTURE = ROOT / "tests/fixtures/status-sample.json"
REFRESH = ROOT / "skills/status/scripts/refresh.py"
SVG_NAMESPACE = "http://www.w3.org/2000/svg"


class DashboardPageTest(unittest.TestCase):
    text = PAGE.read_text(encoding="utf-8") + (PAGE.parent / "dashboard.js").read_text(encoding="utf-8")

    def test_it_is_a_complete_document_that_declares_its_encoding(self):
        head = self.text[:600].lower()
        self.assertTrue(head.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', head)
        self.assertIn("viewport", head)
        title = re.search(r"<title>([^<]+)</title>", self.text).group(1)
        self.assertTrue(2 <= len(title.split()) <= 4, title)

    def test_it_reaches_nothing_outside_the_page(self):
        urls = [u for u in re.findall(r"https?://[^\s\"')<>]+", self.text) if u != SVG_NAMESPACE]
        self.assertEqual(urls, [])
        self.assertNotRegex(self.text, r"(?:src|href)=[\"']?(?:https?:)?//")

    def test_a_content_security_policy_forbids_network_requests(self):
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', self.text).group(1)
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("connect-src", policy)
        self.assertNotIn("unsafe-eval", policy)

    def test_values_never_become_markup(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, self.text)

    def test_the_empty_state_draws_the_plugin_icon(self):
        icon = (ROOT / "assets/icon.svg").read_text(encoding="utf-8")
        for shape in re.findall(r' d="([^"]+)"', icon) + re.findall(r'<rect ([^/]+)/>', icon)[:1]:
            if shape.startswith("M"):
                self.assertIn(shape, self.text)
        self.assertIn('x: 36, y: 54, width: 20, height: 20, rx: 4', self.text)

    def test_it_reads_only_the_sibling_data_file(self):
        self.assertIn('<script src="data.js"></script>', self.text)
        self.assertIn('"data.js?t="', self.text)
        self.assertIn("window.FNL_DATA", self.text)

    def test_local_script_has_no_inline_script_or_handler(self):
        html = PAGE.read_text()
        self.assertEqual(re.findall(r'<script\b[^>]*src="([^"]+)"', html), ['data.js', 'dashboard.js'])
        self.assertNotRegex(html, r'<script\s*>|<link\b|<[^>]+\son[a-z]+\s*=')
        self.assertIn('new Map([', self.text)
        self.assertNotRegex(self.text, r'querySelector(?:All)?\([^"\']')

    def test_title_bar_tabs_fit_375px_without_wrapping(self):
        def rule(selector):
            return re.search(re.escape(selector) + r" \{([^}]+)\}", self.text).group(1)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", rule(".screen"))
        self.assertIn("flex-wrap: nowrap", rule(".bar"))
        self.assertIn("min-width: 0", rule(".tablist"))
        self.assertIn("white-space: nowrap", rule(".tablist button"))
        self.assertIn("border-bottom: 2px solid transparent", rule(".tablist button"))
        self.assertIn("border-bottom-color: var(--good)", rule('.tablist button[aria-selected="true"]'))
        self.assertIn("min-width: 0", rule(".tabpanel"))
        mobile = self.text[self.text.index('@media (max-width: 375px)'):]
        self.assertIn('.tablist button { padding: 6px 5px; }', mobile)
        self.assertIn('.tablist .count { margin-left: 3px; }', mobile)

    def test_the_sample_data_has_exactly_the_keys_refresh_writes(self):
        spec = importlib.util.spec_from_file_location("fnl_refresh", REFRESH)
        refresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(refresh)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"FNL_STATE_DIR": tmp + "/state",
                                                                               "ORCHESTRATION_LEDGER": tmp + "/none.jsonl"}):
            account(self, Path(tmp) / "home")
            built = refresh.build()
        sample = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(set(sample), set(built))
        self.assertEqual(set(sample["kpi"]), set(built["kpi"]))
        self.assertEqual(set(sample["kpi"]["spark"]), set(built["kpi"]["spark"]))
        self.assertEqual(set(sample["delegation"][0]), {"agent", "model", "grade", "runs", "first_pass", "quota", "error", "median_min", "rework", "accepted_unverified"})

    def test_rich_fixture_covers_infographic_acceptance(self):
        data = json.loads(FIXTURE.read_text())
        self.assertEqual(sorted(r['age_min'] for r in data['running']['open']), [5, 20, 31, 45])
        self.assertTrue(all(r['budget_min'] == 30 for r in data['running']['open']))
        first, second = [data['progress']['repositories'][key] for key in ('aaaaaaaa', 'bbbbbbbb')]
        self.assertEqual(sum(len(f['stories']) for f in first['features']), 5)
        self.assertEqual(sum(len(f['stories']) for f in second['features']), 2)
        stories = [story for f in first['features'] for story in f['stories']]
        self.assertIn(45, [story['total'] for story in stories])
        self.assertIn(14, [story['total'] for story in stories])
        self.assertIn(3, [story['total'] for story in stories])
        self.assertEqual({t['state'] for t in first['features'][0]['tasks'] if t['story'] == 'US1'}, {'done', 'in progress', 'accepted, not ticked', 'todo'})
        self.assertEqual(len(data['running']['quota']), 3)
        self.assertTrue(any(r['no_process_found'] for r in data['running']['open']))
        projects = list(data['progress']['repositories'].values())
        self.assertEqual(sum(not p['done'] for p in projects), 3)
        self.assertTrue(any(f['done'] == f['total'] for p in projects for f in p['features']))
        self.assertIn('</script>', json.dumps(data['running']))
        self.assertIn('</script>', json.dumps(data['progress']))

    def test_every_key_in_the_data_is_read_by_the_page(self):
        sample = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for key in sample:
            self.assertIn("D." + key, self.text, "the page never reads " + key)


RUNNER = ROOT / "tests/page_runner.js"


@unittest.skipUnless(shutil.which("node") or Path("/opt/homebrew/bin/node").exists(), "node is not installed")
class DashboardScriptTest(unittest.TestCase):
    """Runs the page's own script in node against a small fake DOM."""

    @staticmethod
    def render(data=None, scenario=None):
        node = shutil.which("node") or "/opt/homebrew/bin/node"
        args = [node, str(RUNNER), str(PAGE), str(data) if data else ""]
        if scenario is not None:
            handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
            json.dump(scenario, handle)
            handle.close()
            args.append(handle.name)
        done = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if done.returncode:
            raise AssertionError(done.stderr[-800:])
        return json.loads(done.stdout)

    def test_tabs_map_every_pane_and_share_the_header(self):
        out = self.render(FIXTURE)
        self.assertEqual([t['text'] for t in out['tabs']], ['Overview', 'Now 7'])
        expected = [['activity', 'router coverage', 'review gate', 'skill and agent use', 'depth vs outcome', 'load cost',
                     'model x effort', 'merge gate', 'quota per dispatch'],
                    ['running now', 'heavy jobs, last 14 days', 'repositories, last 24 h']]
        for index, (tab, panel, panes) in enumerate(zip(out['tabs'], out['panels'], expected)):
            self.assertEqual(tab['attrs']['role'], 'tab')
            self.assertTrue(tab['inTitleBar'])
            self.assertEqual(tab['attrs']['aria-controls'], panel['attrs']['id'])
            self.assertEqual(panel['attrs']['id'], 'panel-' + ['overview', 'now'][index])
            self.assertEqual(panel['attrs']['role'], 'tabpanel')
            self.assertEqual(panel['attrs']['aria-labelledby'], tab['attrs']['id'])
            self.assertEqual(panel['hidden'], index != 0)
            self.assertEqual(tab['attrs']['aria-selected'], str(index == 0).lower())
            self.assertEqual(tab['tabIndex'], 0 if index == 0 else -1)
            for pane in panes: self.assertIn(pane, panel['text'])
        headers = [m['text'].split(' ⓘ')[0] for m in out['picture'] if m['tag'] == 'h2' and m['panel'] == 'panel-now']
        self.assertEqual(headers, ['running now', 'heavy jobs, last 14 days ran · gave up', 'repositories, last 24 h'])
        ids = [n['attrs'].get('id') for n in out['dom']]
        for old in ('agents', 'project', 'delegation', 'reviews'):
            self.assertNotIn('panel-' + old, ids)
            self.assertNotIn('tab-' + old, ids)
        self.assertNotIn('wtitle', ids)
        self.assertRegex(PAGE.read_text(), r'class="dots"[^<]*>.*?</span><div class="tablist".*?</div><div class="theme"')
        coverage = self.marks(out, 'coverage-row')[0]['text']
        self.assertTrue(coverage.startswith('router coverage'))
        self.assertIn('review gate', coverage)
        self.assertFalse(any(m['attrs'].get('role') == 'tablist' for m in out['picture']))
        self.assertIn('cmd', out['shared']); self.assertIn('kpis', out['shared'])
        self.assertIn('veil', self.render()['shared'])
        prompt = self.render(FIXTURE, {'actions': [dict(scope='prompt', tooltip='focus')]})
        self.assertIn('~/finolabs-vibecode — status', prompt['tipStates'][0]['text'])

    def test_click_keyboard_and_hash_navigation(self):
        actions = [{'click': 'Now'}, {'tab': 'Now', 'key': 'ArrowRight'},
                   {'tab': 'Overview', 'key': 'Enter'}, {'tab': 'Overview', 'key': 'End'},
                   {'tab': 'Now', 'key': ' '}, {'tab': 'Now', 'key': 'Home'},
                   {'tab': 'Overview', 'key': 'ArrowLeft'}, {'hash': '#delegation'}]
        out = self.render(FIXTURE, {'actions': actions})
        self.assertEqual([x['selected'] for x in out['states']],
                         [['Now'], ['Now'], ['Overview'], ['Overview'], ['Now'], ['Now'], ['Now'], ['Overview']])
        self.assertEqual([x['focused'] for x in out['states']][1:7],
                         ['Overview', 'Overview', 'Now', 'Now', 'Overview', 'Now'])
        self.assertEqual(out['stored']['fnl-tab'], 'overview')

    def test_hash_storage_validation_and_blocked_storage(self):
        for name in ("overview", "now", "agents", "project", "delegation", "reviews"):
            for scenario in ({"hash": "#" + name, "stored": {"fnl-tab": "reviews"}},
                             {"stored": {"fnl-tab": name}}, {"hash": "#" + name, "storageThrows": True},
                             {"actions": [{"hash": "#" + name}]}):
                with self.subTest(scenario=scenario):
                    out = self.render(FIXTURE, scenario)
                    self.assertEqual([t["text"].split()[0] for t in out["tabs"] if t["attrs"]["aria-selected"] == "true"], ["Now" if name in ("now", "agents", "project") else "Overview"])
        for bad in ("unknown", "__proto__", "constructor", "<img src=hash onerror=alert(2)>", "'][role=tab]", "%3Csvg%3E"):
            for scenario in ({"hash": "#" + bad, "stored": {"fnl-tab": "agents"}},
                             {"stored": {"fnl-tab": bad}}, {"actions": [{"hash": "#" + bad}]}):
                with self.subTest(scenario=scenario):
                    out = self.render(FIXTURE, scenario)
                    self.assertEqual([t["text"].split()[0] for t in out["tabs"] if t["attrs"]["aria-selected"] == "true"], ["Overview"])
                    self.assertNotIn(bad, " ".join(t["text"] for t in out["tabs"]))
                    self.assertNotIn(bad, json.dumps(out["dom"]))
        out = self.render(FIXTURE, {"storageThrows": True, "actions": [{"click": "Now"}]})
        self.assertFalse(out["panels"][1]["hidden"])

    def test_reload_preserves_tab_panel_scroll_and_each_open_table(self):
        changed = self.sample()
        changed["sessions"]["with_edits"] = 98765
        out = self.render(FIXTURE, {"next": changed, "ticks": 2, "after": [{"click": "Overview"}, {"click": "Now"}], "actions": [
            {"panel": "overview", "scrollTop": 160, "open": True}, {"click": "Now"},
            {"panel": "now", "scrollTop": 240, "scrollLeft": 12, "open": True}]})
        self.assertFalse(out["panels"][1]["hidden"])
        self.assertEqual(out["panels"][0]["scrollTop"], 160)
        self.assertEqual(out["panels"][1]["scrollTop"], 240)
        self.assertEqual(out["panels"][1]["scrollLeft"], 12)
        self.assertEqual(out["panels"][0]["open"], [True])
        self.assertEqual(out["panels"][1]["open"], [True])
        self.assertIn("with edits 98765", self.footer_text(out))
        self.assertEqual(out["poll_ms"], [5000])

    def test_reload_keeps_keyboard_focus_independent_of_selection(self):
        changed = self.sample()
        changed["sessions"]["with_edits"] = 98765
        out = self.render(FIXTURE, {"next": changed, "actions": [{"tab": "Overview", "key": "ArrowRight"}]})
        self.assertEqual(out["focused"], "Now")
        self.assertEqual([tab["tabIndex"] for tab in out["tabs"]], [-1, 0])
        self.assertFalse(out["panels"][0]["hidden"])

    def test_placeholder_counts_only_when_sources_exist(self):
        data = self.sample()
        data.update(running={"processes": [{}, {}], "open": [{}]}, progress={"in_progress": 0, "active": [dict(repo="aaaaaaaa", label="Active", hosts=["codex"], sessions=1, last="2026-11-06T10:00:00Z", percent=None)]})
        self.assertEqual([t['text'] for t in self.render_freshness(data)['tabs']], ['Overview', 'Now 2'])
        data.update(running={"open": []}, progress={"in_progress": 0})
        self.assertEqual(self.render_freshness(data)['tabs'][1]['text'], 'Now 0')
        data['running'] = None
        self.assertEqual(self.render_freshness(data)['tabs'][1]['text'], 'Now 0')
        data['progress'] = None
        self.assertEqual(self.render_freshness(data)['tabs'][1]['text'], 'Now')
        out = self.render()
        self.assertEqual([t['text'] for t in out['tabs']], ['Overview', 'Now'])
        self.assertEqual(out['panels'][1]['text'].count('no data: not available yet'), 2)

    @staticmethod
    def marks(out, cls, disclosure=None):
        return [m for m in out['picture'] if cls in m['cls'].split() and
                (m['disclosure'] == disclosure if disclosure is not None else
                 m['disclosure'] not in ('show the data as tables', 'limits'))]

    @classmethod
    def info_text(cls, out, tab):
        return next(m['tooltip'] for m in cls.marks(out, 'info-button')
                    if m['panel'] == 'panel-' + ('now' if tab in ('agents', 'project') else tab) and
                    ('Lanes' if tab == 'agents' else 'not accepted') in m['tooltip'])

    @classmethod
    def footer_text(cls, out):
        return next(m['tooltip'] for m in cls.marks(out, 'info-button')
                    if m['tooltip'].startswith('sources '))

    def test_info_buttons_replace_limits_and_preserve_each_tabs_text(self):
        out = self.render(FIXTURE, {'now': '2026-11-06T10:00:00Z'})
        buttons = self.marks(out, 'info-button')
        self.assertEqual(len(buttons), 3)
        for button in buttons:
            self.assertEqual(button['tag'], 'button')
            self.assertEqual(button['text'], 'ⓘ')
            for key, value in {'type': 'button', 'tabindex': '0',
                               'aria-describedby': 'tip', 'aria-expanded': 'false'}.items():
                self.assertEqual(button['attrs'][key], value)
        self.assertIn('machine-wide, current user only', self.info_text(out, 'agents'))
        self.assertIn('liveness is advisory', self.info_text(out, 'agents'))
        self.assertIn('not accepted remains unfinished', self.info_text(out, 'project'))
        for tab in ('agents', 'project'):
            button = next(m for m in buttons if m['tooltip'] == self.info_text(out, tab))
            self.assertEqual(button['spec']['title'], 'How to read this')
            self.assertLessEqual(len(button['spec']['items']), 5)
            self.assertTrue(all(len(item) < 100 for item in button['spec']['items']))
            self.assertNotIn(button['spec']['items'][0], out['text'])
        self.assertFalse(any(p['tag'] == 'details' and 'limits' in p['cls'].split() for p in out['picture']))
        self.assertNotIn('.limits', PAGE.read_text())
        for text in ('indicative', 'events per day'):
            self.assertIn(text, out['text'])
        css = PAGE.read_text()
        self.assertRegex(css, r'\.info-button \{[^}]*width: 14px; height: 14px;')
        self.assertIn('white-space: pre-line', re.search(r'#tip \{([^}]+)', css)[1])

    def test_info_tooltip_opens_by_keyboard_hover_and_tap_and_dismisses(self):
        for tab in ('agents', 'project', 'footer'):
            with self.subTest(tab=tab):
                actions = [dict(scope=tab, tooltip=event) for event in
                           ('focus', 'escape', 'hover', 'blur', 'hover', 'leave', 'tap', 'tap', 'tap', 'outside')]
                out = self.render(FIXTURE, {'hash': '#' + (tab if tab != 'footer' else 'overview'), 'actions': actions})
                self.assertEqual([state['hidden'] for state in out['tipStates']],
                                 [False, True, True, True, False, True, False, True, False, True])
                text = self.footer_text(out) if tab == 'footer' else self.info_text(out, tab)
                self.assertEqual(' '.join(out['tipStates'][0]['text'].split()), ' '.join(text.split()))
                self.assertEqual(out['tipStates'][0]['attrs']['role'], 'tooltip')
                self.assertEqual(' '.join(out['tipStates'][6]['text'].split()), ' '.join(text.split()))
                self.assertFalse(out['tipStates'][6]['hidden'])
                self.assertTrue(all(button['attrs']['aria-expanded'] == 'false' for button in self.marks(out, 'info-button')))

    def test_info_tooltip_stays_open_when_tapped_or_hovered_to_read_it(self):
        out = self.render(FIXTURE, {'actions': [dict(tooltip='hover'), dict(tooltip='surface'), dict(tooltip='outside')]})
        self.assertEqual([state['hidden'] for state in out['tipStates']], [False, False, True])
        self.assertEqual(out['tipStates'][0]['text'], out['tipStates'][1]['text'])

    def test_capacity_values_have_focusable_exact_text_equivalents(self):
        out = self.render(FIXTURE, {'now': '2026-11-06T10:00:00Z'})
        meters = self.marks(out, 'quota-bricks')
        for meter, value in zip(meters, ('68%', '8%', '42%')):
            self.assertIn('remaining: ' + value, meter['attrs']['aria-label'])
            self.assertEqual(meter['attrs']['role'], 'img')
            self.assertEqual(meter['attrs']['tabindex'], '0')
        self.assertIn('unverified', meters[2]['attrs']['aria-label'])
        slots = self.marks(out, 'slots')[0]
        self.assertEqual(slots['attrs']['aria-label'], '4 of 5 slots lit')
        self.assertEqual(slots['attrs']['tabindex'], '0')
        marker = self.marks(out, 'no-process')[0]
        self.assertEqual(marker['attrs']['aria-label'], 'no process found')
        self.assertEqual(marker['attrs']['aria-hidden'], 'false')
        self.assertEqual(marker['attrs']['role'], 'img')
        self.assertEqual(marker['attrs']['tabindex'], '0')
        out = self.render(FIXTURE, {'actions': [dict(tooltip='focus', target='quota-bricks')]})
        self.assertIn('68%', out['tipStates'][0]['text'])

    def test_live_sessions_marks_explain_sources_and_keep_lanes_unchanged(self):
        data = self.sample()
        for snapshot_on in (False, True):
            data['running']['snapshot']['reason'] = '' if snapshot_on else 'snapshot off'
            out = self.render_freshness(data)
            marks = self.marks(out, 'live-session')
            self.assertEqual([m['text'] for m in marks], ['● 3', '◆ 7', '▲ 2'])
            self.assertEqual(len(self.marks(out, 'lane')), 4)
            for mark in marks:
                self.assertEqual(mark['attrs']['tabindex'], '0')
                for text in ('sessions with activity in the last 15 min', 'from usage events',
                             'not a process count', 'a session idle longer is not shown'):
                    self.assertIn(text, mark['tooltip'])
                self.assertIn('Both usage-session counts' if snapshot_on else 'snapshot off', mark['tooltip'])

    def test_quota_pools_marks_placeholder_stale_and_one_table_row_per_pool(self):
        data = self.sample()
        pool = data['running']['quota'][0]['pools'][0]
        data['running']['quota'] = [dict(agent='claude', pools=[dict(pool, name='week-all'),
            dict(pool, name='session'), dict(pool, name='long-pool-name', unverified=True)]),
            dict(agent='codex', pools=[]), dict(agent='agy', pools=[dict(pool, name='gemini / weekly')])]
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        self.assertEqual(len(self.marks(out, 'quota-block')), 3)
        meters = self.marks(out, 'quota-bricks')
        self.assertEqual(len(meters), 5)
        self.assertEqual(len(self.marks(out, 'quota-pool-icon')), 3)
        self.assertEqual([m['text'] for m in self.marks(out, 'quota-pool-name')], ['long-poo', '—'])
        self.assertIn('long-pool-name', meters[2]['tooltip'])
        self.assertIn('unverified', meters[2]['cls'])
        for meter in (meters[2], meters[3]):
            self.assertEqual(meter['text'].strip(), '?')
        self.assertIn('unread', meters[3]['cls'])
        for text in ('not read', 'quota probe off or no reading yet', 'turn on in /setup'):
            self.assertIn(text, meters[3]['tooltip'])
        for meter in (meters[0], meters[1], meters[2], meters[4]):
            for text in ('remaining', '68%', 'resets', 'measured'):
                self.assertIn(text, meter['tooltip'])
            self.assertNotIn(pool['resets'], meter['tooltip'])  # times are shown human-readable, never as raw ISO
            self.assertNotIn(pool['measured'], meter['tooltip'])
        table = next(m for m in self.marks(out, 'tbl', 'show the data as tables') if m['text'].startswith('quota family'))
        self.assertIn('long-pool-name', table['text'])
        self.assertIn('resets', table['text'])
        self.assertEqual(table['text'].count('68%'), 4)
        data['running']['quota'] = [dict(agent='claude', pools=[dict(pool, name='week-all')] * 10)]
        out = self.render_freshness(data)
        self.assertEqual(len(self.marks(out, 'quota-bricks')), 8)

    def test_quota_tooltip_without_name_uses_pool(self):
        data = self.sample()
        data['running']['quota'][0]['pools'][0].pop('name')
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        meter = self.marks(out, 'quota-bricks')[0]
        self.assertEqual(meter['spec']['sub'], 'pool')
        self.assertNotIn('undefined', meter['tooltip'])

    def test_quota_reset_boundary_and_future_measurement_are_hollow(self):
        data = self.sample()
        pool = data['running']['quota'][0]['pools'][0]
        for measured, reset, stale in (('2026-11-06T01:00:00Z', '2026-11-06T11:00:00Z', False),
                                      ('2026-11-06T08:00:00Z', '2026-11-06T10:00:00Z', True),
                                      ('2026-11-06T10:00:01Z', '2026-11-06T11:00:00Z', True)):
            data['running']['quota'] = [dict(agent='claude', pools=[dict(pool, measured=measured, resets=reset, unverified=False)])]
            out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
            self.assertEqual('unverified' in self.marks(out, 'quota-bricks')[0]['cls'], stale)
            self.assertEqual(sum('lit' in m['cls'].split() for m in self.marks(out, 'quota-brick')), 0 if stale else 7)

    def test_budget_studs_are_bounded_and_huge_or_nonfinite_is_unknown(self):
        data = self.sample()
        template = data['running']['open'][0]
        for budget, studs, state in ((5e9, 1, 'unknown'), (1000000, 60, 'within'), (800, 60, 'within'),
                                     (None, 1, 'unknown'), (0, 1, 'unknown')):
            with self.subTest(budget=budget):
                data['running']['open'] = [dict(template, budget_min=budget)]
                out = self.render_freshness(data)
                self.assertEqual(self.marks(out, 'lane-stud'), [])
                self.assertEqual(self.marks(out, 'lane')[0]['attrs']['data-state'], state)
                if state == 'unknown':
                    self.assertEqual(self.marks(out, 'lane-value')[0]['text'], '5/? m')
                    self.assertEqual(self.marks(out, 'lane-tick'), [])
                    self.assertIn('budget: unknown', self.marks(out, 'lane')[0]['tooltip'])
        for value in ('Infinity', '-Infinity', 'NaN'):
            out = self.render(FIXTURE, {'budgetValue': value})
            self.assertEqual(self.marks(out, 'lane-stud'), [])
            self.assertTrue(all(m['attrs']['data-state'] == 'unknown' for m in self.marks(out, 'lane')))

    def test_positive_verified_quota_always_lights_a_brick(self):
        data = self.sample()
        fractions = (0, .001, .049, .05, .08, .099, .1, .15, 1)
        data['running']['quota'] = [dict(agent=str(fraction), pools=[dict(name='week-all', remaining_fraction=fraction,
            resets='2026-11-07T10:00:00Z', measured='2026-11-06T10:00:00Z', unverified=False)]) for fraction in fractions]
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        bricks = self.marks(out, 'quota-brick')
        for i, (fraction, count) in enumerate(zip(fractions, (0, 1, 1, 1, 1, 1, 1, 2, 10))):
            lit = [m for m in bricks[i*10:(i+1)*10] if 'lit' in m['cls'].split()]
            self.assertEqual(len(lit), count)
            self.assertTrue(all(('low' if fraction <= .1 else 'done') in m['cls'].split() for m in lit))
        data['running']['quota'][1]['pools'][0]['unverified'] = True
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        self.assertTrue(all('lit' not in m['cls'].split() for m in self.marks(out, 'quota-brick')[10:20]))

    def test_a_pool_below_its_weekly_floor_shows_low_and_says_so(self):
        data = self.sample()
        pool = dict(name='week-all', remaining_fraction=.3, resets='2026-11-08T10:00:00Z',
                    measured='2026-11-06T10:00:00Z', unverified=False, floor=40, below_floor=True)
        data['running']['quota'] = [dict(agent='claude', pools=[pool]), dict(agent='codex', pools=[dict(pool, below_floor=False)])]
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        bricks = self.marks(out, 'quota-brick')
        lit = lambda row: [m for m in bricks[row*10:(row+1)*10] if 'lit' in m['cls'].split()]
        self.assertTrue(lit(0) and all('low' in m['cls'].split() for m in lit(0)))
        self.assertTrue(lit(1) and all('done' in m['cls'].split() for m in lit(1)))
        self.assertIn('below your weekly floor', json.dumps(out))
        self.assertIn('below weekly floor 40%', json.dumps(out))
        pool['resets'] = '2026-11-06T09:00:00Z'  # past the reset, routing no longer counts it out
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        self.assertNotIn('below your weekly floor', json.dumps(out))
        pool['resets'] = '2026-11-08T10:00:00Z'
        pool['unverified'] = True  # a stale reading is never marked
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
        self.assertNotIn('below weekly floor', json.dumps(out))

    def test_lanes_have_two_flush_clipped_segments_and_thin_ticks(self):
        data = self.sample()
        run = data['running']['open'][0]
        # Includes non-integral scales and both sides of each threshold.
        for budget in (15, 30, 37, 60):
            for age in (0, budget / 2, budget - .1, budget, budget + .1, budget * 2):
                data['running']['open'] = [dict(run, budget_min=budget, age_min=age)]
                out = self.render_freshness(data)
                segments = self.marks(out, 'lane-segment')
                self.assertEqual(len(segments), 2)
                first, second = [m['attrs'] for m in segments]
                self.assertEqual(float(first['x']) + float(first['width']), float(second['x']))
                self.assertEqual(float(second['x']) * 2 % 1, 0)
                self.assertEqual([m['attrs']['fill'] for m in segments], ['var(--p)', 'var(--crit)'])
                for rect in (first, second):
                    self.assertEqual(rect['height'], '8')
                    self.assertEqual(rect['shape-rendering'], 'crispEdges')
                    self.assertNotIn('rx', rect)
                    self.assertNotIn('stroke', rect)
                self.assertEqual(self.marks(out, 'lane-stud'), [])
                ground = self.marks(out, 'lane-ground')[0]['attrs']
                self.assertEqual((ground['height'], ground['rx']), ('8', '4'))
                self.assertNotIn('stroke', ground)
                self.assertEqual(ground['width'], '100%')
                self.assertNotIn('viewBox', self.marks(out, 'lane-track')[0]['attrs'])
                clip = next(m for m in out['picture'] if m['tag'] == 'clipPath')
                self.assertTrue(any(m['attrs'].get('clip-path') == 'url(#' + clip['attrs']['id'] + ')'
                                    for m in out['picture']))
                for tick in self.marks(out, 'lane-tick'):
                    self.assertEqual((tick['attrs']['width'], tick['attrs']['height'], tick['attrs']['fill']),
                                     ('1', '14', 'var(--faint)'))
                    self.assertEqual(tick['attrs']['transform'], 'translate(-.5 0)')
        # Unused space belongs to the neutral track; clipping ids never collide.
        out = self.render(FIXTURE)
        clips = [m for m in out['picture'] if m['tag'] == 'clipPath']
        self.assertEqual(len(clips), 4)
        self.assertEqual(len({m['attrs']['id'] for m in clips}), 4)

    def test_light_warning_tokens_hatch_and_small_brick_geometry(self):
        css = PAGE.read_text()
        self.assertNotIn('#9a6700', css)
        self.assertEqual(css.count('--warn: #d19a00; --warn-text: #8a6400; --crit: #cf222e;'), 2)
        self.assertIn('--warn: #e3b341; --crit: #ff7b72;', css)
        self.assertIn('--lane-track: var(--line)', css)
        self.assertEqual(css.count('--lane-track: #eeebf0'), 2)
        out = self.render(FIXTURE, {'now': '2026-11-06T10:00:00Z'})
        for index, mark in enumerate(out['picture']):
            if mark['tag'] == 'pattern':
                stripes = []
                for child in out['picture'][index + 1:]:
                    if child['tag'] != 'rect':
                        break
                    stripes.append(child['attrs']['fill'])
                self.assertEqual(stripes, ['var(--warn)'])
        for cls, size in (('task-brick', ('15', '11')), ('quota-brick', ('14', '10')),
                          ('slot', ('18', '13')), ('project-done', ('22', '17'))):
            self.assertTrue(all((m['attrs']['width'], m['attrs']['height']) == size for m in self.marks(out, cls)))
        low = next(m for m in self.marks(out, 'quota-brick') if 'low' in m['cls'].split())
        pos = out['picture'].index(low)
        self.assertEqual(next(m['attrs']['fill'] for m in out['picture'][pos:] if m['cls'] == 'brick-body'), 'var(--crit)')

    def test_each_rich_tooltip_kind_has_structure_and_plain_aria_facts(self):
        cases = [('project', 'task-brick', 'T001', ['agent / model', 'session / host'], 0, 1, 0),
                 ('project', 'merged', 'T301 to T302', ['done', 'agent on it', 'not accepted', 'to do'], 0, 0, 0),
                 ('agents', 'lane', None, ['elapsed', 'budget', 'check at', 'cap'], 0, 0, 1),
                 ('agents', 'quota-bricks', 'claude quota', ['remaining', 'resets', 'measured'], 0, 0, 1),
                 ('agents', 'slots', 'slots', ['lit', 'claude', 'codex', 'antigravity', 'source'], 0, 0, 0),
                 ('project', 'active-host', 'claude', ['sessions'], 0, 0, 0),
                 ('agents', 'no-process', 'no process', [], 1, 0, 0),
                 ('agents', 'info-button', 'How to read this', [], 5, 0, 0),
                 ('project', 'info-button', 'How to read this', [], 5, 0, 0)]
        for tab, target, title, labels, items, chips, bars in cases:
            with self.subTest(kind=target, tab=tab):
                out = self.render(FIXTURE, {'hash': '#' + tab, 'actions': [dict(scope=tab, tooltip='focus', target=target)]})
                tip = out['tipStates'][0]
                self.assertFalse(tip['hidden'])
                parts = tip['picture']
                self.assertEqual(sum(m['cls'] == 'tip-divider' for m in parts), 1)
                titles = [m['text'] for m in parts if m['cls'] == 'tip-title']
                self.assertEqual(len(titles), 1)
                if title:
                    self.assertEqual(titles[0], title)
                self.assertEqual([m['text'] for m in parts if m['cls'] == 'tip-label'], labels)
                self.assertEqual(sum(m['cls'] == 'tip-item' for m in parts), items)
                self.assertEqual(sum('tip-chip' in m['cls'].split() for m in parts), chips)
                self.assertEqual(sum(m['cls'] == 'tip-bar' for m in parts), bars)
                self.assertLessEqual(items, 5)
                self.assertNotIn('img', [m['tag'] for m in parts])
                self.assertNotIn('script', [m['tag'] for m in parts])
        for mark in out['picture']:
            if mark.get('spec') and isinstance(mark['spec'], dict):
                self.assertEqual(mark['attrs']['data-tip'], '')
                self.assertIn('aria-label', mark['attrs'])
                self.assertNotIn('\n', mark['attrs']['aria-label'])
        js = (PAGE.parent / 'dashboard.js').read_text()
        self.assertIn('new WeakMap()', js)
        self.assertNotIn('getAttribute("data-tip")', js)
        css = PAGE.read_text()
        for declaration in ('max-height: 60vh', 'max-width: 260px', 'padding: 10px', 'border-radius: 8px', 'overflow-y: auto'):
            self.assertIn(declaration, re.search(r'#tip \{([^}]+)', css)[1])
        self.assertIn('tip-fade 120ms', css)
        self.assertIn('font-variant-numeric: tabular-nums', re.search(r'\.tip-value \{([^}]+)', css)[1])

    def test_hostile_structured_tooltip_values_are_inert_and_tap_pins(self):
        data = self.sample()
        attack = '<img src=x onerror=alert(1)></script><script>alert(2)</script>'
        for run in data['running']['open']:
            run.update(agent=attack, model=attack, task=attack)
        data['running']['quota'][0]['agent'] = attack
        for task in data['progress']['repositories']['aaaaaaaa']['features'][0]['tasks']:
            task.update(runs=[dict(agent=attack, model=attack)], sessions=[dict(id=attack, host=attack)])
        for tab, target in (('agents', 'lane'), ('agents', 'quota-bricks'), ('project', 'task-brick')):
            with self.subTest(target=target):
                out = self.render_freshness(data, {'hash': '#' + tab, 'actions': [
                    dict(scope=tab, tooltip='tap', target=target), dict(scope=tab, tooltip='leave', target=target),
                    dict(scope=tab, tooltip='surface', target=target), dict(scope=tab, tooltip='outside', target=target)]})
                self.assertEqual([tip['hidden'] for tip in out['tipStates']], [False, False, False, True])
                self.assertIn(attack, out['tipStates'][0]['text'])
                for tip in out['tipStates']:
                    self.assertNotIn('img', [m['tag'] for m in tip['picture']])
                    self.assertNotIn('script', [m['tag'] for m in tip['picture']])
                    self.assertFalse(any(k.startswith('on') for m in tip['picture'] for k in m['attrs']))
        # The quota's user-supplied title is rendered literally and never stored in a content attribute.
        out = self.render_freshness(data, {'actions': [dict(tooltip='focus', target='quota-bricks')]})
        self.assertIn(attack, out['tipStates'][0]['text'])
        self.assertEqual(self.marks(out, 'quota-bricks')[0]['attrs']['data-tip'], '')

    def test_quota_rounds_tooltip_and_aria_and_legacy_strings_still_work(self):
        data = self.sample()
        data['running']['quota'][0]['pools'][0]['remaining_fraction'] = .6799999999
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z',
            'actions': [dict(tooltip='focus', target='quota-bricks')]})
        meter = self.marks(out, 'quota-bricks')[0]
        self.assertEqual(meter['spec']['rows'][0], ['remaining', '68%'])
        self.assertIn('remaining: 68%', meter['attrs']['aria-label'])
        self.assertNotIn('67.999', out['tip']['text'])
        out = self.render(FIXTURE, {'actions': [dict(tooltip='hover', target='lane-tick')]})
        self.assertEqual(out['tip']['text'], 'check deadline: half budget')
        self.assertFalse(any(m['cls'] == 'tip-title' for m in out['tip']['picture']))

    def test_footer_dot_uses_ten_minutes_and_six_hours_not_one_minute(self):
        data = self.freshness_data()
        data['freshness']['latest_event'] = {}
        for minutes, state in ((1, 'fresh'), (5, 'fresh'), (10, 'fresh'), (10.01, 'quiet'),
                               (120, 'quiet'), (360, 'quiet'), (360.01, 'stale'), (420, 'stale')):
            out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z', 'advance_ms': minutes * 60000})
            self.assertEqual(self.marks(out, 'status-dot')[0]['attrs']['data-state'], state)
        data['freshness']['latest_event'] = {'claude': None, 'codex': 'unknown'}
        out = self.render_freshness(data, {'now': '2026-11-06T10:05:00Z'})
        self.assertEqual(self.marks(out, 'status-dot')[0]['attrs']['data-state'], 'fresh')
        data['freshness']['latest_event'] = {'codex': '2026-11-06T09:49:00Z'}
        out = self.render_freshness(data, {'now': '2026-11-06T10:05:00Z'})
        self.assertEqual(self.marks(out, 'status-dot')[0]['attrs']['data-state'], 'quiet')

    def test_finished_project_uses_a_teal_check_brick_and_no_tasks_is_not_done(self):
        out = self.render(FIXTURE)
        marks = self.marks(out, 'project-done')
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]['tag'], 'svg')
        self.assertEqual(marks[0]['attrs']['aria-label'], 'done')
        self.assertEqual(marks[0]['attrs']['aria-hidden'], 'false')
        self.assertEqual(marks[0]['attrs']['width'], '22')
        self.assertEqual(len(self.marks(out, 'done-check')), 1)
        self.assertIn('stroke', self.marks(out, 'done-check')[0]['attrs'])
        self.assertEqual([m['text'] for m in self.marks(out, 'active-percent')], ['46%', ''])
        done_index = next(i for i, m in enumerate(out['picture']) if 'project-done' in m['cls'].split())
        body = next(m for m in out['picture'][done_index:] if 'brick-body' in m['cls'].split())
        self.assertEqual(body['attrs']['fill'], 'var(--h2)')

    def test_merged_brick_tooltip_has_state_counts_instead_of_task_paragraphs(self):
        out = self.render(FIXTURE, {'hash': '#project', 'actions': [dict(scope='project', tooltip='hover', target='merged')]})
        tip = out['tipStates'][0]
        self.assertFalse(tip['hidden'])
        self.assertEqual(next(m['text'] for m in tip['picture'] if m['cls'] == 'tip-title'), 'T301 to T302')
        self.assertEqual([m['text'] for m in tip['picture'] if m['cls'] == 'tip-label'],
                         ['done', 'agent on it', 'not accepted', 'to do'])
        self.assertEqual([m['text'] for m in tip['picture'] if m['cls'] == 'tip-value'], ['2', '0', '0', '0'])

    def test_footer_dot_relative_age_and_tables_last_on_every_tab(self):
        data = self.freshness_data()
        cases = [('2026-11-06T10:00:00Z', None, 'fresh', 'updated 0 min ago'),
                 ('2026-11-06T10:00:00Z', '2026-11-06T09:44:59Z', 'quiet', 'updated 0 min ago'),
                 ('2026-11-06T10:00:00Z', 'unknown', 'fresh', 'updated 0 min ago'),
                 ('2026-11-06T10:01:00Z', None, 'quiet', 'updated 1 min ago'),
                 ('2026-11-06T10:03:00Z', None, 'quiet', 'updated 3 min ago')]
        for now, codex, state, relative in cases:
            with self.subTest(now=now, codex=codex):
                current = json.loads(json.dumps(data))
                if codex is not None:
                    current['freshness']['latest_event']['codex'] = codex
                out = self.render_freshness(current, {'now': now})
                self.assertEqual(self.marks(out, 'status-dot')[0]['attrs']['data-state'], state)
                self.assertEqual(self.marks(out, 'updated')[0]['text'], relative)
                self.assertNotIn('sources ', out['text'])
                self.assertNotIn('built ', out['text'])
                self.assertIn('sources hooks', self.footer_text(out))
                self.assertIn('sessions ', self.footer_text(out))
                self.assertIn('quota: ', self.footer_text(out))
        # The compact age follows generated, independently of the build timestamp.
        data['freshness']['built_at'] = '2026-11-06T10:02:50Z'
        data['freshness']['latest_event'] = {'codex': '2026-11-06T10:02:50Z'}
        out = self.render_freshness(data, {'now': '2026-11-06T10:03:00Z'})
        self.assertEqual(self.marks(out, 'updated')[0]['text'], 'updated 3 min ago')
        self.assertEqual(self.marks(out, 'status-dot')[0]['attrs']['data-state'], 'fresh')
        css = PAGE.read_text()
        for selector, color in (('.status-dot', '--status-fresh'), ('.status-dot[data-state="quiet"]', '--warn'),
                                ('.status-dot[data-state="stale"]', '--crit')):
            rule = re.search(re.escape(selector) + r' \{([^}]+)', css)[1]
            self.assertIn('background: var(' + color + ')', rule)
        for tab in ('overview', 'now'):
            out = self.render(FIXTURE, {'actions': [{'click': tab.title()}]})
            index = ('overview', 'now').index(tab)
            children = out['panelChildren'][index]
            self.assertEqual(children[-2]['cls'], 'status')
            self.assertEqual(children[-1]['tag'], 'details')
            self.assertTrue(children[-1]['text'].startswith('show the data as tables'))
            self.assertEqual(len(self.marks(out, 'status')), 1)
        data['generated'] = None
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'updated')[0]['text'], 'updated time unknown')
        data['generated'] = '2099-01-01T00:00:00Z'
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'updated')[0]['text'], 'updated 0 min ago')

    def test_completion_is_floored_for_project_spec_and_story(self):
        for done, total, percent in ((408, 410, 99), (56, 57, 98), (1, 3, 33),
                                     (2, 3, 66), (0, 5, 0), (5, 5, 100)):
            with self.subTest(done=done, total=total):
                data = self.sample()
                feature = dict(feature=1, done=done, total=total, tasks=[],
                               stories=[dict(story='US1', done=done, total=total)])
                data['progress']['repositories'] = {'aaaaaaaa': dict(features=[feature], done=done == total)}
                data['progress']['active'] = [dict(repo='aaaaaaaa', label='A', hosts=['codex'],
                    sessions=2, last='2026-11-06T09:48:00Z', percent=percent if done < total else None)]
                out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z'})
                if done == total:
                    self.assertEqual(self.marks(out, 'active-percent'), [])
                    self.assertEqual(self.marks(out, 'project-done')[0]['attrs']['aria-label'], 'done')
                    self.assertEqual(self.marks(out, 'story'), [])
                    self.assertTrue(any('100%' in m['text'] for m in self.marks(out, 'tbl', 'show the data as tables')))
                else:
                    self.assertEqual(self.marks(out, 'active-percent')[0]['text'], str(percent) + '%')
                    self.assertEqual(self.marks(out, 'project-done'), [])
                    self.assertIn(str(percent) + '%', self.marks(out, 'story')[0]['tooltip'])

    def test_active_strip_hosts_relative_time_and_no_task_list(self):
        data = self.sample()
        attack = '<img src=x onerror=alert(1)>'
        data['progress']['active'] = [dict(repo='aaaaaaaa', label=attack, hosts=['claude', 'codex', 'antigravity'],
            sessions=3, last='2026-11-06T09:48:00Z', percent=66),
            dict(repo='eeeeeeee', label='repo eeee', hosts=['codex'], sessions=1,
                 last='2026-11-06T09:00:00Z', percent=None)]
        out = self.render_freshness(data, {'now': '2026-11-06T10:00:00Z', 'hash': '#project'})
        rows = self.marks(out, 'active-project')
        self.assertEqual([r['attrs']['data-repo'] for r in rows], ['aaaaaaaa', 'eeeeeeee'])
        self.assertIn(attack, rows[0]['text'])
        self.assertNotIn('3 sessions · 24h', rows[0]['text'])
        self.assertIn('last 12 min ago', rows[0]['text'])
        self.assertNotIn('no task list', rows[1]['text'])
        self.assertIn('no task list', rows[1]['tooltip'])
        self.assertEqual(len(self.marks(out, 'active-percent')), 2)
        self.assertEqual([m['spec']['title'] for m in self.marks(out, 'active-host')],
                         ['claude', 'codex', 'antigravity', 'codex'])
        self.assertEqual(len({m['text'] for m in self.marks(out, 'active-host')}), 3)
        self.assertNotIn('img', out['tags'])
        data['progress']['active'] = []
        self.assertIn('No named repository active in the last 24 hours. Run /finolabs-vibecode:status inside a repository to add it.', self.render_freshness(data)['text'])

    def test_short_and_long_budget_track_uses_hard_cap(self):
        data = self.sample()
        template = data['running']['open'][0]
        for budget, age, cap in ((15, 24, 25), (60, 85, 80)):
            data['running']['open'] = [dict(template, budget_min=budget, age_min=age)]
            out = self.render_freshness(data)
            widths = [float(m['attrs']['width']) for m in self.marks(out, 'lane-segment')]
            self.assertAlmostEqual(sum(widths), round(min(560, age / cap * 560) * 2) / 2)
            self.assertAlmostEqual(float(self.marks(out, 'check-tick')[0]['attrs']['x'].rstrip('%')), budget / 2 / cap * 100)
            self.assertAlmostEqual(float(self.marks(out, 'budget-tick')[0]['attrs']['x'].rstrip('%')), round(budget / cap * 560 * 2) / 2 / 560 * 100)
            self.assertEqual(self.marks(out, 'lane-stud'), [])
            self.assertEqual(self.marks(out, 'lane')[0]['attrs']['data-state'], 'cap' if age > cap else 'over')

    def test_accepted_without_verification_is_visible_per_agent(self):
        data = self.sample()
        data['accepted_unverified'] = [{'agent': 'codex', 'count': 2}, {'agent': 'claude', 'count': 0}]
        out = self.render_freshness(data)
        tables = self.marks(out, 'tbl', 'show the data as tables')
        table = next(row for row in tables if row['text'].startswith('accepted without verification'))
        self.assertEqual(table['panel'], 'panel-overview')
        for value in ('codex', '2', 'claude', '0'):
            self.assertIn(value, table['text'])
        self.assertIn('accepted without verification', out['panels'][0]['text'])
        bars = [m for m in self.marks(out, 'r') if 'accepted without verification' in m['tooltip']]
        self.assertEqual([m['tooltip'] for m in bars], ['codex: 2 accepted without verification',
                                                     'claude: 0 accepted without verification'])
        data['accepted_unverified'] = []
        self.assertIn('no finished runs in this period', self.render_freshness(data)['text'])

    def test_review_gate_and_moved_tables(self):
        out = self.render(FIXTURE, {'hash': '#agents', 'actions': [{'hash': '#reviews'}, {'hash': '#project'}, {'hash': '#__proto__'}, {'hash': '#reviews'}, dict(scope='overview', tooltip='focus', target='review-summary')]})
        self.assertEqual([x['selected'] for x in out['states'][:4]], [['Overview'], ['Now'], ['Overview'], ['Overview']])
        self.assertIn('25%', self.marks(out, 'review-figure')[0]['text'])
        distribution = self.marks(out, 'review-distribution')[0]
        self.assertEqual(distribution['attrs']['role'], 'img')
        self.assertEqual([m['attrs']['data-count'] for m in self.marks(out, 'review-round')], ['1', '1', '2'])
        tip = out['tipStates'][0]
        chains = [m for m in tip['picture'] if m['cls'] == 'tip-review-chain']
        self.assertEqual(len(chains), 4)
        dots = [m for m in tip['picture'] if 'review-dot' in m['cls']]
        self.assertEqual(len(dots), 14)
        self.assertEqual(sum('approve' in m['cls'] for m in dots), 3)
        self.assertIn('+6', tip['text'])
        self.assertNotIn('aaaaaaaa', tip['text']); self.assertNotIn('Fino tools', tip['text'])
        self.assertNotIn('repo-3f2a', tip['text']); self.assertNotIn('#31', tip['text'])
        tables = self.marks(out, 'tbl', 'show the data as tables')
        for title in ('delegation', 'kept and handed off', 'kept by the coordinator', 'reviews'):
            self.assertTrue(any(row['panel'] == 'panel-overview' and row['text'].startswith(title) for row in tables), title)
        self.assertTrue(any('REWORK → REWORK' in row['text'] for row in tables))
        self.assertFalse(any(m['tag'] == 'h2' and ('delegation' in m['text'] or 'Judge' in m['text']) for m in out['picture']))
        data = self.sample(); data['review_stats'] = dict(total=3, reworked=1)
        self.assertIn('66%', self.marks(self.render_freshness(data), 'review-figure')[0]['text'])
        data['reviews'] = data['reviews'] * 4
        capped = self.render_freshness(data, {'actions': [dict(scope='overview', tooltip='focus', target='review-summary')]})
        self.assertEqual(sum(m['cls'] == 'tip-review-chain' for m in capped['tipStates'][0]['picture']), 12)

    def test_agents_lego_lanes_slots_quota_and_hostile_values(self):
        out = self.render(FIXTURE, {'hash': '#agents', 'now': '2026-11-06T10:00:00Z'})
        lanes = self.marks(out, 'lane')
        self.assertEqual([m['attrs']['data-run'] for m in lanes],
                         ['</script><img src=x onerror=alert(1)>', 'run3', 'run2', 'run1'])
        self.assertEqual([m['attrs']['data-state'] for m in lanes], ['cap', 'over', 'check', 'within'])
        self.assertEqual([m['attrs']['x'] for m in self.marks(out, 'check-tick')], ['37.5%'] * 4)
        self.assertEqual([m['attrs']['x'] for m in self.marks(out, 'budget-tick')], ['75%'] * 4)
        self.assertEqual([m['tag'] for m in self.marks(out, 'lane-track')], ['svg'] * 4)
        self.assertEqual(self.marks(out, 'lane-stud'), [])
        segments = self.marks(out, 'lane-segment')
        self.assertEqual([float(m['attrs']['width']) for m in segments],
                         [420, 140, 420, 14, 280, 0, 70, 0])
        self.assertEqual([m['attrs']['fill'] for m in segments[:2]], ['var(--p)', 'var(--crit)'])
        self.assertEqual([m['text'] for m in self.marks(out, 'lane-value')], ['45/30 m', '31/30 m', '20/30 m', '5/30 m'])
        tasks = self.marks(out, 'lane-task')
        self.assertTrue(all(m['tooltip'] is None for m in tasks))
        self.assertTrue(all(m['tooltip'] is None for m in self.marks(out, 'lane-identity')))
        self.assertIn('</script>', tasks[2]['text'])
        self.assertIn('no process', self.marks(out, 'no-process')[0]['tooltip'])
        self.assertEqual(self.marks(out, 'no-process')[0]['tag'], 'svg')
        self.assertEqual(self.marks(out, 'agent-kpis'), [])
        slots = self.marks(out, 'slot')
        self.assertEqual(len(slots), 5)
        self.assertEqual(sum('lit' in m['cls'].split() for m in slots), 4)
        quota = self.marks(out, 'quota-bricks')
        self.assertEqual(len(quota), 3)
        self.assertEqual([m['text'].strip() for m in quota], ['', '', '?'])
        self.assertTrue(all(value in m['tooltip'] for value, m in zip(['68%', '8%', '42%'], quota)))
        self.assertIn('unverified', quota[2]['cls'])
        blocks = self.marks(out, 'quota-brick')
        self.assertEqual(len(blocks), 30)
        self.assertEqual([sum('lit' in m['cls'].split() for m in blocks[i:i+10]) for i in range(0, 30, 10)], [7, 1, 0])
        self.assertIn('low', blocks[10]['cls'].split())
        self.assertEqual(self.marks(out, 'capacity-caption')[2]['text'], 'claude quota')
        self.assertEqual(self.marks(out, 'process-counts'), [])
        self.assertTrue(any('</script>' in (m.get('tooltip') or '') for m in lanes))
        tables = self.marks(out, 'tbl', 'show the data as tables')
        self.assertTrue(any('agent state' in row['text'] and 'past the check time' in row['text'] for row in tables))
        self.assertTrue(any('process roots' in row['text'] and 'descendants' in row['text'] for row in tables))
        notes = self.info_text(out, 'agents')
        self.assertIn('machine-wide', notes)
        self.assertIn('liveness is advisory', notes)
        self.assertNotIn('img', out['tags'])
        self.assertNotIn('script', out['tags'])

    def test_lego_geometry_and_mobile_wrap_contract(self):
        css = PAGE.read_text()
        def rule(selector):
            return re.search(r"(?m)^" + re.escape(selector) + r" \{([^}]+)\}", css).group(1)
        for cls in ('.lane-identity', '.lane-task', '.active-label'):
            self.assertIn('text-overflow: ellipsis', rule(cls))
            self.assertIn('overflow: hidden', rule(cls))
        for cls in ('.lane', '.active-project'):
            self.assertIn('grid-template-columns: 150px minmax(0, 1fr) 54px', rule(cls))
            self.assertIn('gap: 14px', rule(cls))
        self.assertIn('grid-template-columns: 30px minmax(0, 1fr) 38px', rule('.story'))
        self.assertIn('gap: 2px', rule('.cells'))
        self.assertIn('align-items: start', rule('.story'))
        self.assertIn('margin-top: 8px', rule('.story + .story'))
        self.assertNotIn('position: sticky', rule('.story-label'))
        self.assertIn('.story + .story { margin-top: 6px; }', css[css.index('@media (max-width: 375px)'):])
        self.assertGreater(css.index('@media (max-width: 375px)'), css.index('.story + .story { margin-top: 8px; }'))
        self.assertIn('align-self: start', rule('.story-label'))
        self.assertIn('flex-wrap: wrap', rule('.cells'))
        self.assertIn('width: 15px; height: 11px', rule('.task-brick'))
        self.assertIn('stroke-dasharray: 2 2', rule('.quota-bricks.unverified .brick-body'))
        self.assertIn('font-size: 22px', rule('.active-percent'))
        self.assertIn('font-variant-numeric: tabular-nums', rule('.active-percent'))
        mobile = css[css.index('@media (max-width: 560px) {\n  .lane'):]
        for declaration in ('max-height', 'overflow'):
            self.assertNotIn(declaration, rule('.tabpanel'))  # the browser's own scrollbar scrolls the page
        self.assertIn('.lane { grid-template-columns: minmax(0, 1fr) 64px;', mobile)
        self.assertIn('.lane-label { grid-column: 1 / -1; }', mobile)
        self.assertIn('.project-detail { grid-column: 1 / -1; grid-row: 2; }', mobile)

    def test_story_priority_and_task_phase_then_id_order(self):
        data = self.sample()
        data['progress']['active'] = [dict(repo='bbbbbbbb', label='Shop app', hosts=['codex'], sessions=1, last='2026-11-06T10:00:00Z', percent=33)]
        f = data['progress']['repositories']['bbbbbbbb']['features'][0]
        f['tasks'] += [dict(id='T009', story='US1', phase=1, state='todo'),
                       dict(id='T001', story='US1', phase=2, state='todo')]
        out = self.render_freshness(data)
        self.assertEqual([m['attrs']['data-story'] for m in self.marks(out, 'story')], ['US1', 'US2'])
        self.assertEqual([m['attrs']['data-task'] for m in self.marks(out, 'task-brick')][:4], ['T009', 'T011', 'T012', 'T001'])
        f['stories'][1]['priority'] = 4
        self.assertEqual([m['attrs']['data-story'] for m in self.marks(self.render_freshness(data), 'story')], ['US2', 'US1'])

    def test_finished_story_plural(self):
        data = self.sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][0]
        feature['stories'].append(dict(story='US8', total=2, done=2, priority=3))
        out = self.render_freshness(data)
        self.assertEqual([m['text'] for m in self.marks(out, 'finished-stories')], ['+2 done'])

    def test_agents_empty_state_and_omitted_quota(self):
        data = self.sample()
        # Unmatched machine processes stay in the info tooltip; only open dispatches light slots.
        data['running'] = dict(open=[], processes=[dict(family='codex')], snapshot=dict(reason='snapshot off'), ledger_note='')
        out = self.render_freshness(data, {'hash': '#agents'})
        self.assertEqual(len(self.marks(out, 'ghost-brick')), 3)
        self.assertIn('No open dispatches', out['panels'][1]['text'])
        self.assertEqual(len(self.marks(out, 'slot')), 5)
        self.assertFalse(any('lit' in m['cls'].split() for m in self.marks(out, 'slot')))
        self.assertEqual(self.marks(out, 'quota-bricks'), [])
        self.assertEqual(self.marks(out, 'agent-value'), [])
        data['running']['parallel_limit'] = 3
        out = self.render_freshness(data)
        self.assertEqual(len(self.marks(out, 'slot')), 3)
        self.assertEqual(self.marks(out, 'capacity-caption')[0]['text'], 'slots (3)')

    def test_parallel_capacity_above_five_family_tooltip_and_unknown(self):
        data = self.sample()
        running = data['running']
        running.update(parallel_limit=12, parallel_source='host config', family_slots={
            'claude': dict(open=1, cap=None), 'codex': dict(open=3, cap=3),
            'antigravity': dict(open=0, cap=None)})
        out = self.render_freshness(data)
        self.assertEqual(len(self.marks(out, 'slot')), 12)
        self.assertEqual(sum('lit' in m['cls'].split() for m in self.marks(out, 'slot')), 4)
        mark = self.marks(out, 'slots')[0]
        self.assertEqual(mark['spec']['rows'], [['lit', '4 of 12'], ['claude', '1 open'],
                         ['codex', '3 open of cap 3'], ['antigravity', '0 open'], ['source', 'host config']])
        self.assertEqual(mark['attrs']['aria-label'], '4 of 12 slots lit')
        running.update(parallel_source='project settings', parallel_project='demo')
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'slots')[0]['spec']['rows'][-2:],
                         [['source', 'project settings'], ['project', 'demo']])
        running.update(parallel_project=None)
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'slots')[0]['spec']['rows'][-1], ['project', 'unnamed'])
        running.update(parallel_project='x' * 41)
        out = self.render_freshness(data)
        self.assertNotIn('project', [row[0] for row in self.marks(out, 'slots')[0]['spec']['rows']])
        running.update(parallel_limit=None, family_slots=None, parallel_source='unknown', parallel_project=None)
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'slot'), [])
        self.assertEqual(self.marks(out, 'slots')[0]['attrs']['aria-label'], 'parallel slots unknown')
        self.assertEqual(self.marks(out, 'capacity-caption')[0]['text'], 'slots (?)')

    def pipeline_sample(self):
        data = self.sample()
        data['progress'] = json.loads((ROOT / 'tests/fixtures/status-pipeline.json').read_text())
        return data

    def test_pipeline_keeps_story_lanes_only_under_first_active_chain(self):
        data = self.pipeline_sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][1]
        feature['tasks'][-1]['story'] = None
        feature['stories'][0].update(total=3)
        out = self.render_freshness(data)
        self.assertEqual(len(self.marks(out, 'pipeline-tasks')), 1)
        self.assertEqual(len(self.marks(out, 'story')), 2)
        icons = self.marks(out, 'story-no-tag')
        self.assertEqual(len(icons), 1)
        self.assertEqual(icons[0]['tag'], 'svg')
        self.assertEqual(icons[0]['spec']['title'], 'no story tag')
        self.assertEqual(icons[0]['spec']['rows'], [['done / total', '0 / 1']])
        pane = ' '.join(m['text'] for m in self.marks(out, 'active-project'))
        self.assertNotIn('untagged', pane)
        self.assertNotIn('undefined', pane)

    def test_story_no_tag_icon_replaces_label_and_bricks_are_clipped(self):
        data = self.sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][0]
        feature['tasks'][0].update(story=None, state='accepted, not ticked')
        out = self.render_freshness(data)
        self.assertTrue(self.marks(out, 'story-no-tag'))
        self.assertTrue(all('untagged' not in m['text'] for m in self.marks(out, 'active-project')))
        self.assertIn('.lego-brick { display: block; flex: none; overflow: hidden; }', PAGE.read_text())

    def test_pipeline_sources_shapes_known_stages_and_neutral_unknown(self):
        out = self.render_freshness(self.pipeline_sample(), {'hash': '#now'})
        items = self.marks(out, 'pipeline-item')
        self.assertEqual([m['text'] for m in self.marks(out, 'pipeline-ordinal')], ['016', '015', '#3', '#2'])
        blocks = self.marks(out, 'pipeline-block')
        self.assertEqual([m['attrs']['data-stage'] for m in blocks[:7]], ['spec', 'spec', 'plan', 'design', 'tasks', 'verify', 'review'])
        self.assertEqual(blocks[0]['spec']['sub'], 'Spec Kit')
        self.assertIn('status line says draft', blocks[0]['tooltip'])
        unknown = next(m for m in blocks if m['attrs']['data-state'] == 'unknown')
        self.assertIn('unknown', unknown['cls'].split())
        self.assertIn('no status stated', unknown['tooltip'])
        self.assertEqual(unknown['spec']['sub'], 'docs/specs index')
        self.assertEqual([m['text'] for m in self.marks(out, 'pipeline-percent')], ['50%'])
        self.assertEqual(len(items), 4)
        self.assertEqual(len(self.marks(out, 'pipeline-chain')), 4)
        self.assertEqual(len(self.marks(out, 'pipeline-chevron')), len(blocks))
        self.assertTrue(all(m['tag'] == 'path' for m in self.marks(out, 'pipeline-face')))
        self.assertNotIn('undefined', ' '.join(m['text'] for m in self.marks(out, 'active-project')))
        self.assertFalse(any(m['attrs'].get('data-stage') == 'ship' for m in blocks))
        self.assertEqual(len(self.marks(out, 'package-brick')), 4)
        self.assertIn('deferred', self.marks(out, 'package-brick')[2]['cls'].split())
        self.assertIn('no status stated', self.marks(out, 'package-brick')[1]['tooltip'])
        self.assertEqual(len(self.marks(out, 'pipeline-tasks')), 1)
        self.assertEqual(len(self.marks(out, 'task-brick')), 4)
        self.assertEqual(len(self.marks(out, 'work-strip')), 2)
        self.assertEqual([m['text'] for m in self.marks(out, 'pipeline-finished')], ['✓ 1', '✓ 1'])
        self.assertIn('spec 013 · done · status line says draft', self.marks(out, 'pipeline-finished')[0]['tooltip'])
        self.assertTrue(all(m['tag'] == 'span' for m in blocks))
        self.assertTrue(all(m['tag'] == 'svg' for m in self.marks(out, 'task-brick') + self.marks(out, 'package-brick')))

    def test_pipeline_review_chips_final_presence_and_flush_progress_segments(self):
        out = self.render_freshness(self.pipeline_sample())
        self.assertEqual([m['text'].strip() for m in self.marks(out, 'pipeline-review')], ['✓', ''])
        self.assertEqual(self.marks(out, 'pipeline-review')[0]['spec']['rows'], [['files', 2], ['final', 'present']])
        self.assertIn('no approval inferred', self.marks(out, 'pipeline-review')[0]['tooltip'])
        self.assertEqual(len(self.marks(out, 'review-final')), 1)
        segments = self.marks(out, 'pipeline-segment')
        self.assertEqual([m['attrs']['x'] for m in segments], ['0', '21', '31.5'])
        self.assertEqual(sum(float(m['attrs']['width']) for m in segments), 42)
        for left, right in zip(segments, segments[1:]):
            self.assertEqual(float(left['attrs']['x']) + float(left['attrs']['width']), float(right['attrs']['x']))
        clips = [m['attrs']['id'] for m in out['picture'] if m['tag'] == 'clipPath']
        self.assertEqual(len(clips), len(set(clips)))

    def test_pipeline_review_glyphs_and_solid_labels(self):
        data = self.pipeline_sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][1]
        feature['stages'].append(dict(stage='ship', state='active', done=0, total=1))
        out = self.render_freshness(data)
        chips = self.marks(out, 'pipeline-review')
        self.assertEqual([m['attrs']['data-review'] for m in chips], ['code', 'security'])
        self.assertEqual([m['spec']['title'] for m in chips], ['code review artefacts', 'security review artefacts'])
        for chip in chips:
            self.assertNotRegex(chip['text'], r'code|sec')
        for chain in self.marks(out, 'pipeline-chain'):
            self.assertNotRegex(chain['text'], r'\b(?:code|sec|security)\b')
        self.assertEqual(len(self.marks(out, 'pipeline-icon-code')), 1)
        self.assertEqual(len(self.marks(out, 'pipeline-icon-security')), 1)
        self.assertTrue(all(m['tag'] == 'svg' and m['attrs']['aria-hidden'] == 'true'
                            for m in self.marks(out, 'pipeline-icon')))
        labels = [m['text'] for m in self.marks(out, 'pipeline-label')]
        self.assertIn('tasks 50%', labels)
        self.assertIn('verify', labels)
        self.assertIn('ship', labels)
        self.assertNotIn('undefined', out['text'])
        segments = self.marks(out, 'pipeline-segment')
        self.assertEqual(segments[0]['attrs']['fill'], 'var(--h2)')
        self.assertIn('.pipeline-block.done { color: var(--on2); }', PAGE.read_text())
        self.assertIn('.pipeline-block.todo .pipeline-face { fill: none; stroke: var(--line); }', PAGE.read_text())

    def test_pipeline_trailing_chips_are_icon_first_with_rich_counts(self):
        data = self.pipeline_sample()
        p = data['progress']['repositories']['bbbbbbbb']
        p['work'] = {'done': 78, 'needs-attention': 2}
        out = self.render_freshness(data)
        strip = self.marks(out, 'work-strip')[0]
        self.assertEqual(strip['text'].strip(), '78 2')
        self.assertEqual(strip['spec']['title'], 'ledger runs: 78 accepted, 2 need attention')
        self.assertEqual(len(self.marks(out, 'pipeline-icon-run')), 2)
        first_strip = next(i for i, m in enumerate(out['picture']) if 'work-strip' in m['cls'].split())
        self.assertIn('pipeline-icon-run', out['picture'][first_strip + 1]['cls'].split())
        self.assertEqual(self.marks(out, 'work-label'), [])
        for mark in self.marks(out, 'pipeline-finished'):
            self.assertRegex(mark['text'], r'^✓ \d+$')
            self.assertIn('finished items', mark['tooltip'])
        for chip in self.marks(out, 'work-chip'):
            self.assertIn('ledger runs:', chip['tooltip'])
        self.assertIn('.work-chip.done { background: var(--h2); border-color: var(--h2); color: var(--on2); }', PAGE.read_text())
        self.assertIn('.work-chip.needs-attention { background: var(--warn); border-color: var(--warn); color: var(--on2); }', PAGE.read_text())

    def test_pipeline_unfinished_cap_newest_order_finished_collapse_and_single_active_bricks(self):
        data = self.pipeline_sample()
        p = data['progress']['repositories']['aaaaaaaa']
        active = p['features'][1]
        p['features'] += [dict(active, feature=n) for n in range(17, 24)]
        out = self.render_freshness(data)
        self.assertEqual([m['text'] for m in self.marks(out, 'pipeline-ordinal')][:5], ['023', '022', '021', '020', '019'])
        self.assertEqual(self.marks(out, 'pipeline-more')[0]['text'], '+4')
        self.assertIn('spec 018', self.marks(out, 'pipeline-more')[0]['tooltip'])
        self.assertEqual(len(self.marks(out, 'pipeline-tasks')), 1)
        self.assertEqual(len(self.marks(out, 'task-brick')), 4)
        self.assertEqual(self.marks(out, 'pipeline-finished')[0]['text'], '✓ 1')
        tables = [m for m in out['picture'] if m['disclosure'] == 'show the data as tables']
        self.assertTrue(any('spec 017' in m['text'] for m in tables))

    def test_pipeline_percent_floored_unknown_and_ledger_attention_tooltips(self):
        data = self.pipeline_sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][1]
        tasks_stage = next(s for s in feature['stages'] if s['stage'] == 'tasks')
        for done, total, expected in ((408, 410, '99%'), (56, 57, '98%'), (1, 3, '33%'), (2, 3, '66%'), (0, 5, '0%'), (5, 5, '100%')):
            tasks_stage.update(done=done, total=total)
            out = self.render_freshness(data)
            self.assertEqual(self.marks(out, 'pipeline-percent')[0]['text'], expected)
        chips = self.marks(out, 'work-chip')
        self.assertEqual([m['text'] for m in chips if 'needs-attention' in m['cls'].split()], ['2', '1'])
        self.assertTrue(all('Exact project join' in m['tooltip'] for m in chips))
        self.assertEqual(len(self.marks(out, 'pipeline-item')), 4)  # no per-run ledger bricks

    def test_pipeline_source_c_retains_identity_only_with_searched_sources_and_ledger_limit(self):
        data = self.pipeline_sample()
        data['progress']['active'] = data['progress']['active'][-1:]
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'pipeline-item'), [])
        self.assertEqual(self.marks(out, 'work-strip'), [])
        row = self.marks(out, 'active-project')[0]
        self.assertNotIn('pipeline-project', row['cls'].split())
        for source in ('Spec Kit', 'docs/specs', 'docs/spec', 'release packages', 'ledger', 'no Ledger project override'):
            self.assertIn(source, row['tooltip'])
        self.assertIn('Synthetic unrecognised', row['text'])
        self.assertIn('last', row['text'])
        self.assertEqual(len(self.marks(out, 'active-host')), 1)

    def test_pipeline_tables_keep_source_status_stages_and_packages(self):
        out = self.render_freshness(self.pipeline_sample())
        table_text = ' '.join(m['text'] for m in out['picture'] if m['disclosure'] == 'show the data as tables')
        for text in ('Spec Kit', 'status line says draft', 'plan · done', 'package 2 · unknown', 'docs/specs index', 'ledger'):
            self.assertIn(text, table_text)

    def test_pipeline_brick_and_chevron_fills_use_theme_tokens_not_literal_green(self):
        js = (PAGE.parent / 'dashboard.js').read_text()
        for fill in re.findall(r'\bfill\s*:\s*([^,;}\n]+)', PAGE.read_text() + js):
            self.assertNotRegex(fill, r'#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(|\b\w*green\b')
        out = self.render_freshness(self.pipeline_sample())
        done_packages = [m for m in self.marks(out, 'package-brick') if 'done' in m['cls'].split()]
        self.assertTrue(done_packages)
        for mark in done_packages:
            pos = out['picture'].index(mark)
            fills = [m['attrs']['fill'] for m in out['picture'][pos + 1:pos + 5]
                     if m['cls'] in ('brick-stud', 'brick-body')]
            self.assertEqual(fills, ['var(--h2)'] * 3)
        self.assertIn('.pipeline-block.done .pipeline-face { fill: var(--h2)', PAGE.read_text())

    def test_pipeline_new_shapes_reuse_tokens_and_fit_narrow_container_rules(self):
        css = PAGE.read_text()
        self.assertIn('.pipeline-project .project-detail { grid-column: 1 / -1; grid-row: 2; }', css)
        self.assertIn('.pipeline-chain { display: flex;', css)
        self.assertIn('.pipeline-block.unknown .pipeline-face { stroke-dasharray: 3 2;', css)
        self.assertIn('.pipeline-label { position: relative; display: inline-flex;', css)
        self.assertIn('.pipeline-block.active .pipeline-label { background: var(--raised); color: var(--fg);', css)
        self.assertIn('.pipeline-block.done .pipeline-face { fill: var(--h2)', css)
        self.assertIn('.pipeline-chain { display: flex; flex: none; flex-wrap: nowrap;', css)
        out = self.render_freshness(self.pipeline_sample())
        self.assertNotIn('img', out['tags'])
        self.assertNotIn('script', out['tags'])

    def test_named_project_story_bricks_and_tables(self):
        out = self.render(FIXTURE, {'hash': '#project', 'now': '2026-11-06T10:00:00Z'})
        rows = self.marks(out, 'active-project')
        self.assertEqual([p['attrs']['data-repo'] for p in rows], ['aaaaaaaa', 'cccccccc', 'eeeeeeee'])
        self.assertEqual(out['tabs'][1]['text'], 'Now 7')
        self.assertNotIn('repo bbbb', out['panels'][1]['text'])
        self.assertNotIn('repo dddd', out['panels'][1]['text'])
        self.assertEqual(self.marks(out, 'project-disclosure'), [])
        self.assertTrue(all(r['tag'] == 'div' for r in rows))
        self.assertEqual([p['text'] for p in self.marks(out, 'active-percent')], ['46%', ''])
        self.assertEqual([p['attrs']['data-story'] for p in self.marks(out, 'story')], ['US1', 'US4', 'US3'])
        self.assertEqual([p['text'] for p in self.marks(out, 'story-label')], ['US1', 'US4', 'US3'])
        cells = self.marks(out, 'task-brick')
        self.assertEqual(len(cells), 14 + 23 + 3)
        self.assertEqual(Counter(m['attrs']['data-state'] for m in cells[:14]),
                         dict(done=3, active=4, accepted=4, todo=3))
        self.assertEqual(Counter(m['attrs']['data-state'] for m in cells[-3:]), dict(done=1, todo=2))
        self.assertTrue(all(p['tag'] == 'svg' and p['disclosure'] is None for p in cells))
        self.assertEqual({p['attrs']['data-state'] for p in cells}, {'done', 'active', 'accepted', 'todo'})
        self.assertEqual([p['text'] for p in self.marks(out, 'spec-label')], ['spec 003'])
        self.assertEqual([p['text'] for p in self.marks(out, 'finished-stories')], ['+1 done'])
        self.assertFalse(any(p['attrs']['data-task'] in ('T005', 'T090') for p in cells))
        self.assertEqual(len(self.marks(out, 'brick-stud')), 2 * len(self.marks(out, 'lego-brick')))
        bodies = self.marks(out, 'brick-body')
        self.assertTrue(any(p['attrs']['fill'].startswith('url(#brick-hatch-') for p in bodies))
        self.assertTrue(any(p['attrs']['fill'] == 'none' and p['attrs']['stroke'] == 'var(--line)' for p in bodies))
        tips = [p['tooltip'] for p in cells]
        self.assertTrue(any(all(t in tip for t in ('T002', 'agent on it', 'codex', 'session1', '</script>')) for tip in tips))
        tables = [p for p in out['picture'] if p['disclosure'] == 'show the data as tables']
        self.assertTrue(any('repository completion' in p['text'] and '46%' in p['text'] for p in tables))
        self.assertTrue(any('T090' in p['text'] for p in tables), 'finished feature remains in tables')
        self.assertTrue(all(p['disclosure'] == 'show the data as tables' for p in out['picture'] if p['tag'] == 'table'))
        self.assertNotIn('img', out['tags'])
        self.assertNotIn('script', out['tags'])

    def test_project_bricks_remain_visible_after_data_refresh(self):
        changed = self.sample()
        changed['progress']['active'][0]['sessions'] = 4
        out = self.render(FIXTURE, {'hash': '#project', 'next': changed})
        self.assertEqual(self.marks(out, 'project-disclosure'), [])
        self.assertEqual(len(self.marks(out, 'task-brick')), 40)
        self.assertEqual(out['panels'][1]['attrs']['data-enter'], 'true')

    def test_long_story_merges_consecutive_tasks_with_state_precedence(self):
        out = self.render(FIXTURE, {'hash': '#project'})
        cells = self.marks(out, 'task-brick')[14:37]
        self.assertEqual(len(cells), 23)
        self.assertEqual(sum(int(m['attrs']['data-count']) for m in cells), 45)
        self.assertEqual([m['attrs']['data-state'] for m in cells[:4]], ['done', 'todo', 'accepted', 'active'])
        self.assertTrue(all(int(m['attrs']['data-count']) == 2 for m in cells[:-1]))
        self.assertEqual(cells[-1]['attrs']['data-count'], '1')
        self.assertEqual(cells[0]['spec']['title'], 'T301 to T302')
        self.assertEqual(sum(row[1] for row in cells[0]['spec']['rows']), 2)
        self.assertIn('T345', cells[-1]['tooltip'])
        self.assertEqual([m['style']['--snap-delay'] for m in self.marks(out, 'task-brick')][:3], ['0ms', '10ms', '20ms'])

    def test_story_merge_boundary_and_stagger_cap(self):
        data = self.sample()
        feature = data['progress']['repositories']['aaaaaaaa']['features'][0]
        feature['stories'] = [dict(story='US1', total=36, done=0), dict(story='US2', total=37, done=0)]
        feature['tasks'] = [dict(id=f'T{n:03}', story=story, state='todo', phase=1)
                            for story, size in [('US1', 36), ('US2', 37)] for n in range(1, size + 1)]
        feature.update(total=73, done=0)
        out = self.render_freshness(data, {'hash': '#project'})
        bricks = self.marks(out, 'task-brick')
        self.assertEqual(len(bricks), 36 + 19)
        self.assertEqual([int(m['attrs']['data-count']) for m in bricks[:36]], [1] * 36)
        self.assertEqual(sum(int(m['attrs']['data-count']) for m in bricks[36:]), 37)
        self.assertEqual(bricks[49]['style']['--snap-delay'], '490ms')
        self.assertTrue(all(m['style']['--snap-delay'] == '500ms' for m in bricks[50:]))

    def test_task_svg_geometry_tokens_and_unique_hatches(self):
        out = self.render_freshness(self.sample())
        bricks = self.marks(out, 'task-brick')
        self.assertTrue(all(m['attrs']['width'] == '15' and m['attrs']['height'] == '11' for m in bricks))
        self.assertTrue(all(m['attrs']['viewBox'] == '0 0 15 11' for m in bricks))
        patterns = [m for m in out['picture'] if m['tag'] == 'pattern']
        self.assertEqual(len({m['attrs']['id'] for m in patterns}), len(patterns))
        self.assertTrue(all(m['attrs']['patternUnits'] == 'userSpaceOnUse' for m in patterns))
        self.assertNotIn('innerHTML', (PAGE.parent / 'dashboard.js').read_text())

    def test_header_only_projects_without_unfinished_tasks_and_hostile_name(self):
        data = self.sample()
        name = '<img src=x onerror=alert(1)> very long project name'
        data['progress']['active'][0]['label'] = name
        data['progress']['active'][0]['percent'] = 28.9
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'active-percent')[0]['text'], '28%')
        self.assertEqual(self.marks(out, 'active-label')[0]['tooltip'], name)
        self.assertEqual([len(m['text'].strip()) for m in self.marks(out, 'project-detail')][1:], [0, 0])
        self.assertNotIn('img', out['tags'])

    def test_single_legend_follows_all_project_blocks(self):
        out = self.render(FIXTURE, {'hash': '#project'})
        self.assertEqual(len(self.marks(out, 'task-legend')), 1)
        self.assertEqual([m['text'].strip() for m in self.marks(out, 'legend-item')],
                         ['done', 'agent on it', 'done, not accepted', 'to do'])
        self.assertEqual([m['cls'].split()[1] for m in self.marks(out, 'legend-brick')],
                         ['done', 'active', 'accepted', 'todo'])
        self.assertGreater(out['picture'].index(self.marks(out, 'task-legend')[0]),
                           out['picture'].index(self.marks(out, 'active-project')[-1]))

    def test_empty_named_list_and_latest_activity_order_ignores_priority(self):
        data = self.sample()
        data['progress']['active'][1]['last'] = '2026-11-06T10:01:00Z'
        out = self.render_freshness(data, {'hash': '#project'})
        self.assertEqual([p['attrs']['data-repo'] for p in self.marks(out, 'active-project')], ['cccccccc', 'aaaaaaaa', 'eeeeeeee'])
        data['progress']['active'] = [dict(repo='bbbbbbbb', label='', hosts=[], sessions=1, last='2026-11-06T10:00:00Z')]
        out = self.render_freshness(data, {'hash': '#project'})
        self.assertIn('No named repository active in the last 24 hours. Run /finolabs-vibecode:status inside a repository to add it.', out['panels'][1]['text'])
        self.assertEqual(self.marks(out, 'active-project'), [])
        self.assertEqual(self.marks(out, 'project-disclosure'), [])
        self.assertEqual(out['tabs'][1]['text'], 'Now 4')
        self.assertFalse(any('ghost' in p['cls'] for p in out['picture'] if p.get('panel') == 'panel-now'))

    def test_activity_input_coercion_and_named_cap(self):
        data = self.sample()
        row = data['progress']['active'][0]
        row.update(hosts=['codex', '__proto__', {}, 'codex'], percent='66.9', last={})
        out = self.render_freshness(data)
        self.assertEqual(self.marks(out, 'active-percent')[-1]['text'], '66%')
        self.assertIn('last unavailable', self.marks(out, 'active-project')[-1]['text'])
        self.assertEqual([m['spec']['title'] for m in self.marks(out, 'active-host')].count('codex'), 2)
        for bad in ('<img>', {}, None):
            row.update(hosts=bad, percent=bad, last=bad)
            out = self.render_freshness(data)
            self.assertEqual(self.marks(out, 'active-percent')[-1]['text'], '')
            self.assertNotIn('NaN', out['panels'][1]['text'])
        data['progress']['active'] = [dict(repo=str(n), label='Named', hosts=[], sessions=1, last='2026-11-06T10:00:00Z') for n in range(20)]
        out = self.render_freshness(data)
        self.assertEqual(len(self.marks(out, 'active-project')), 12)
        self.assertEqual(out['tabs'][1]['text'], 'Now 16')

    def test_motion_scoped_to_visible_tab_and_once_per_changed_data(self):
        page = PAGE.read_text()
        self.assertRegex(page, r'@media \(prefers-reduced-motion: reduce\)\s*\{\s*\*, \*::before, \*::after \{ animation: none !important; transition: none !important;')
        for selector, body in re.findall(r'([^{}]+)\{([^{}]+)\}', page.split('</style>')[0]):
            if 'animation:' in body and any(name in body for name in ('amount-grow', 'brick-snap', 'brick-breathe')):
                self.assertTrue(all('.tabpanel:not([hidden])' in part for part in selector.split(',')))
        out = self.render(FIXTURE, {'actions': [{'click': 'Now'}, {'click': 'Overview'}]})
        self.assertTrue(all(p['attrs'].get('data-enter') != 'true' for p in out['panels'] if p['hidden']))
        again = self.render(FIXTURE, {'actions': [{'click': 'Now'}, {'click': 'Overview'}, {'click': 'Now'}]})
        self.assertEqual(again['panels'][1]['attrs'].get('data-enter'), 'false')
        self.assertTrue(any('active' in p['cls'].split() for p in self.marks(out, 'task-brick')))

    def test_running_panel_off_and_failed_snapshots_do_not_claim_zero_processes(self):
        for reason in ('snapshot off', 'ps timed out'):
            data = self.sample()
            data['running'] = dict(processes=[], open=[], snapshot=dict(time='now', reason=reason, apps={}), ledger_note='')
            out = self.render_freshness(data)
            self.assertIn(reason, self.info_text(out, 'agents'))
            self.assertNotIn('No command-line agent processes found', self.info_text(out, 'agents'))
            self.assertNotIn('processes named claude: 0', self.info_text(out, 'agents'))

    @staticmethod
    def tip_lines(spec):
        return ([spec['title']] if spec.get('title') else []) + ([spec['sub']] if spec.get('sub') else []) + \
            ['%s: %s' % (a, b) for a, b in spec.get('rows', [])] + list(spec.get('items', []))

    def test_dashboard_metrics_panes_render_from_the_sample(self):
        out = self.render(FIXTURE)
        overview, now = out['panels'][0]['text'], out['panels'][1]['text']
        order = [overview.index(name) for name in ('load cost', 'model x effort', 'merge gate', 'quota per dispatch',
                                                    'accepted without verification')]
        self.assertEqual(order, sorted(order))
        for text in ('12 runs recorded no effort', 'implement', 'review', 'advise', 'L1 L2 L3 L4 L5', '71%',
                     'approve -> merge p50 38m · p90 6h50m · overrides 2', 'measured 15 of 52 finished runs',
                     'no-review 9', 'merge-state 2', 'unclassified 1'):
            self.assertIn(text, overview)
        self.assertNotIn('committee', overview.split('show the data as tables')[0])
        self.assertNotIn('independence', overview.split('show the data as tables')[0])  # a zero reason has no bar
        for text in ('12s / 10m wait p50 / p90', '5 give-ups', '3 peak queue'):
            self.assertIn(text, now)
        self.assertLess(now.index('running now'), now.index('heavy jobs, last 14 days'))
        self.assertLess(now.index('heavy jobs, last 14 days'), now.index('repositories, last 24 h'))
        columns = [m for m in self.marks(out, 'col')]
        self.assertEqual(len([m for m in columns if m['panel'] == 'panel-overview']), 12)
        self.assertEqual(len([m for m in columns if m['panel'] == 'panel-now']), 14)
        week = next(m for m in columns if m['panel'] == 'panel-overview' and m['spec']['rows'][0] == ['runs', 6])
        self.assertEqual(week['spec']['title'], 'week of 4 Oct 2026')
        self.assertEqual(week['spec']['rows'], [['runs', 6], ['passed', 3], ['blocked', 3]])
        day = next(m for m in columns if m['panel'] == 'panel-now' and m['spec']['title'] == '27 Oct 2026')
        self.assertEqual(day['spec']['rows'], [['ran', 5], ['gave up', 2], ['denied', 0], ['peak queue', 3]])
        at = out['picture'].index(day)
        self.assertEqual([m['cls'] for m in out['picture'][at + 1:at + 3]], ['b', 'a'])  # give-ups stacked on runs

    def test_small_groups_are_open_and_unshaded(self):
        out = self.render(FIXTURE)
        cells = self.marks(out, 'hm-c')
        self.assertEqual(len(cells), 40)
        open_cells = [m for m in cells if 'open' in m['cls'].split()]
        self.assertEqual(len(open_cells), 2)
        for cell in open_cells:
            self.assertEqual(cell['text'].strip(), 'n<5')
            self.assertNotIn('data-l', cell['attrs'])
        shaded = [m for m in cells if 'data-l' in m['attrs']]
        self.assertEqual(len(shaded), 6)
        self.assertTrue(all(m['text'].strip().endswith('%') for m in shaded))
        self.assertEqual(len([m for m in cells if 'none' in m['cls'].split()]), 32)
        # Quota bars only: class `open`, perhaps with `neg` (a negative median); heatmap cells carry `hm-c` too.
        bars = [m for m in out['picture'] if m['tag'] == 'i' and 'open' in m['cls'].split()
                and set(m['cls'].split()) <= {'open', 'neg'} and m['disclosure'] is None]
        self.assertEqual(len(bars), 2)
        self.assertEqual([m['style'].get('background') for m in bars], [None, None])
        self.assertEqual(out['panels'][0]['text'].split('show the data as tables')[0].count('n<5'), 4)

    def test_dashboard_metrics_columns_are_named_images_in_a_group(self):
        out = self.render(FIXTURE)
        charts = self.marks(out, 'cols')
        self.assertEqual(len(charts), 2)
        for chart in charts:
            self.assertEqual(chart['attrs']['role'], 'group')
            self.assertTrue(chart['attrs']['aria-label'])
        columns = self.marks(out, 'col')
        self.assertEqual(len(columns), 26)
        for col in columns:
            self.assertEqual((col['attrs']['role'], col['attrs']['tabindex']), ('img', '0'))
            self.assertTrue(col['attrs']['aria-label'].startswith(col['spec']['title']))

    def test_dashboard_metrics_focusable_marks_name_what_they_are_before_the_tooltip(self):
        out = self.render(FIXTURE)
        cells = self.marks(out, 'hm-c')
        for cell in cells:
            if 'none' in cell['cls'].split():
                self.assertEqual(cell['attrs'].get('aria-hidden'), 'true')
                self.assertNotIn('tabindex', cell['attrs'])
                continue
            label, shown = cell['attrs']['aria-label'], cell['text'].strip()
            self.assertEqual(cell['attrs']['role'], 'img')
            self.assertRegex(label, r'^(implement|review|advise|[a-z]+), .+ · .+ · .+, L[1-5], first pass ' + re.escape(shown) + r'\. runs ')
        self.assertTrue(any('n<5' in c['attrs'].get('aria-label', '') for c in cells))
        bars = [m for m in self.marks(out, 'r') if isinstance(m.get('spec'), dict) and m['spec'].get('title', '').startswith('pool ')]
        self.assertEqual(len(bars), 4)  # the fixture's four quota pairs, two of them n<5
        for bar in bars:
            self.assertEqual(bar['attrs']['role'], 'group')
            label = bar['attrs']['aria-label']
            self.assertRegex(label, r'^[^,]+ · [^,]+, (n<5|-?\d+\.\d pp)\. pool ')
            self.assertTrue(bar['text'].startswith(label.split(', ')[0]))
        reasons = [m for m in self.marks(out, 'r') if isinstance(m.get('spec'), dict) and m['spec'].get('title', '').endswith(' runs')]
        self.assertGreaterEqual(len(reasons), 3)  # no-review, merge-state, unclassified at least
        for row in reasons:
            self.assertEqual((row['attrs']['role'], row['attrs']['tabindex']), ('group', '0'))
            reason, runs = row['spec']['title'][:-len(' runs')].split(': ')
            self.assertTrue(row['attrs']['aria-label'].startswith('%s, %s. %s: %s runs; ' %(reason, runs, reason, runs)))
            self.assertIn(row['spec']['items'][0], row['attrs']['aria-label'])
        figs = self.marks(out, 'figs')
        self.assertEqual(len(figs), 1)
        self.assertEqual(figs[0]['attrs']['role'], 'group')
        self.assertTrue(figs[0]['attrs']['aria-label'].startswith('12s / 10m wait p50 / p90, 5 give-ups, 3 peak queue. heavy jobs'))
        lines = [m for m in self.marks(out, 'meta') if 'data-tip' in m['attrs']]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertEqual(line['attrs']['role'], 'group')
            self.assertTrue(line['attrs']['aria-label'].startswith(line['text'].strip() + '. '))

    def test_quota_bars_use_a_signed_scale_and_mark_a_negative_median(self):
        data = self.sample()
        base = data['quota_spend']['rows'][0]
        data['quota_spend']['rows'] = [dict(base, model='up', effort='high', median_pp=7.2, pairs=6, small=False),
                                       dict(base, model='down', effort='high', median_pp=-7.2, pairs=5, small=False),
                                       dict(base, model='half', effort='low', median_pp=-3.6, pairs=8, small=False)]
        out = self.render_freshness(data)
        rows = [m for m in self.marks(out, 'r') if isinstance(m.get('spec'), dict) and m['spec'].get('title', '').startswith('pool ')]
        self.assertEqual([r['attrs']['aria-label'].split('. ')[0] for r in rows],
                         ['up · high, 7.2 pp', 'down · high, -7.2 pp', 'half · low, -3.6 pp'])
        bars = [next(m for m in out['picture'][out['picture'].index(r):] if m['tag'] == 'i') for r in rows]
        self.assertEqual([b['style']['width'] for b in bars], ['100%', '100%', '50%'])
        self.assertEqual([b['style']['background'] for b in bars], ['var(--p)', 'var(--p2)', 'var(--p2)'])
        self.assertEqual(['neg' in b['cls'].split() for b in bars], [False, True, True])

    def test_metrics_grids_let_a_wide_heatmap_scroll_inside_its_own_container(self):
        css = PAGE.read_text()
        self.assertRegex(css, r'\.pane \.body \{[^}]*grid-template-columns: minmax\(0, 1fr\)')
        self.assertRegex(css, r'\.hm \{[^}]*overflow-x: auto')
        js = (PAGE.parent / 'dashboard.js').read_text()
        self.assertRegex(js, r'function stack\(kids\) \{[^}]*gridTemplateColumns = "minmax\(0, 1fr\)"')

    def test_dashboard_metrics_tooltips_stay_within_their_line_limits(self):
        out = self.render(FIXTURE)
        limits = []
        for m in out['picture']:
            spec = m.get('spec')
            if not isinstance(spec, dict) or m['disclosure'] is not None:
                continue
            cls = m['cls'].split()
            if 'hm-c' in cls:
                limits.append((spec, 5))
            elif 'col' in cls:
                limits.append((spec, 4 if m['panel'] == 'panel-overview' else 5))
            elif 'figs' in cls or spec.get('title', '').startswith(('pool ', 'n ')) or \
                    spec.get('title', '').endswith(' runs') and 'r' in cls:
                limits.append((spec, 4))
        self.assertGreaterEqual(len(limits), 6 + 12 + 14 + 1 + 4 + 5 + 1)
        for spec, limit in limits:
            lines = self.tip_lines(spec)
            self.assertLessEqual(len(lines), limit, lines)
            for line in lines:
                self.assertLessEqual(len(line), 80, line)

    def test_dashboard_metrics_empty_states_keep_pane_size(self):
        data = self.sample()
        reasons = dict(scorecard='no finished runs in this period', quota_spend='ledger could not be read',
                       merge_gate='no merge check recorded yet', heavy_jobs='no heavy job recorded in 14 days')
        for key in reasons:
            data[key] = None
        data['missing'] = reasons
        out = self.render_freshness(data)
        text = ' '.join(p['text'] for p in out['panels'])
        for reason in reasons.values():
            self.assertIn('no data: ' + reason, text)
        sections = [m for m in out['picture'] if m['tag'] == 'section']
        for title in ('model x effort', 'merge gate', 'quota per dispatch', 'heavy jobs, last 14 days'):
            section = next(m for m in sections if m['text'].startswith(title))
            self.assertIn('no data:', section['text'])
        self.assertGreaterEqual(len([m for m in self.marks(out, 'ghost')]), 40)
        tables = ' '.join(m['text'] for m in out['picture'] if m['disclosure'] == 'show the data as tables' and m['tag'] == 'h3')
        for title in ('model x effort', 'merge gate', 'quota per dispatch', 'heavy jobs'):
            self.assertNotIn(title, tables)

    def test_dashboard_metrics_tables_in_both_disclosures(self):
        out = self.render(FIXTURE)
        def titles(panel):
            return [m['text'] for m in out['picture'] if m['tag'] == 'h3' and m['panel'] == panel
                    and m['disclosure'] == 'show the data as tables']
        for title in ('model x effort', 'merge gate', 'quota per dispatch'):
            self.assertIn(title, titles('panel-overview'))
        self.assertIn('heavy jobs', titles('panel-now'))
        text = ' '.join(m['text'] for m in self.marks(out, 'tbl', 'show the data as tables'))
        for row in ('implement / L3 / claude / claude-opus-5-5 / medium 7 71% 0.4 1', 'review / L3 / claude / claude-opus-5-5 / high 3 n<5',
                    'blocked: no-review 9', 'blocked: unclassified 1', 'approve -> merge p90 6h50m', 'overrides 2',
                    'week of 4 Oct 2026: runs / passed 6 / 3', 'agy / gemini/5h / gemini-4-pro / unset 1 -0.5 (n<5)',
                    'unmeasured: no later reading 9', 'unreadable ledger lines 0',
                    '2026-10-27 5 2 0 3', '2026-10-20 0 0 0 —', 'outcome: gave-up-timeout 3', 'result: start-failed 1'):
            self.assertIn(row, text)
        # One table row per week of the merge gate, all twelve, and every reason.
        self.assertEqual(len(re.findall(r'week of \d{1,2} [A-Z][a-z]{2} \d{4}: runs', text)), 12)
        self.assertEqual(text.count('blocked: '), 9)
        self.assertNotIn('more rows in the ledger summary', text)

    def test_merge_gate_rounds_summary_is_focusable_and_has_an_empty_state(self):
        data = self.sample()
        data['merge_gate']['rounds'] = dict(n=3, p50=0, p90=7)
        out = self.render_freshness(data)
        label = 'review rework rounds per pull request'
        summary = next(m for m in out['picture'] if m['attrs'].get('aria-label', '').startswith(label))
        self.assertEqual((summary['attrs']['role'], summary['attrs']['tabindex']), ('group', '0'))
        self.assertIn('median 0 · p90 7', summary['text'])
        tables = ' '.join(m['text'] for m in self.marks(out, 'tbl', 'show the data as tables'))
        self.assertIn('review rework rounds median / p90 0 / 7', tables)

        del data['merge_gate']['rounds']
        out = self.render_freshness(data)
        self.assertIn('no review rework rounds recorded in this period', ' '.join(p['text'] for p in out['panels']))

    def test_dashboard_metrics_tooltips_carry_the_fixed_lines(self):
        out = self.render(FIXTURE)
        specs = [m['spec'] for m in out['picture'] if isinstance(m.get('spec'), dict) and m['disclosure'] is None]
        cell = next(s for s in specs if s.get('title') == 'runs 7')
        self.assertEqual(self.tip_lines(cell), ['runs 7', 'first pass: 71%', 'rework rounds: 0.4 (mean)', 'escalations: 1',
                                                'escalation: later run, same task, more effort or new model'])
        bar = next(s for s in specs if s.get('title') == 'pool session/5h')
        self.assertEqual(self.tip_lines(bar), ['pool session/5h', 'pairs: 6', 'median drop: 3.5 pp',
                                               'includes any interactive use of that install'])
        line = next(s for s in specs if s.get('title') == 'n 12')
        self.assertEqual(self.tip_lines(line), ['n 12', 'unchecked: 3', 'joins best-effort review events by PR number',
                                                'owner merges as reported; counted within retention'])
        caption = next(s for s in specs if s.get('title') == 'unmeasured runs')
        self.assertEqual(len(self.tip_lines(caption)), 6)

    def test_dashboard_metrics_truncation_and_unreadable_lines_are_stated(self):
        data = self.sample()
        data['scorecard']['truncated'] = 3
        data['quota_spend']['truncated'] = 2
        data['quota_spend']['unreadable'] = 4
        out = self.render_freshness(data)
        tables = ' '.join(m['text'] for m in self.marks(out, 'tbl', 'show the data as tables'))
        self.assertIn('3 more rows in the ledger summary', tables)
        self.assertIn('2 more rows in the ledger summary', tables)
        caption = next(m['spec'] for m in out['picture'] if isinstance(m.get('spec'), dict)
                       and m['spec'].get('title') == 'unmeasured runs')
        self.assertEqual(self.tip_lines(caption)[-1], '4 unreadable ledger lines: no run measured')

    def test_dashboard_metrics_add_no_fragment_storage_key_and_values_stay_text(self):
        self.assertEqual(sorted(set(re.findall(r'localStorage\.setItem\(([^,]+),', DashboardPageTest.text))), ['"fnl-tab"', 'KEY'])
        data = self.sample()
        hostile = '<img src=x onerror=alert(1)>'
        data['scorecard']['rows'][0]['model'] = hostile
        data['quota_spend']['rows'][0]['pool'] = hostile
        data['heavy_jobs']['days'][0]['date'] = hostile
        out = self.render_freshness(data)
        self.assertNotIn('img', out['tags'])
        self.assertIn(hostile, out['text'])
        self.assertEqual(sorted(out['stored']), ['fnl-tab'])

    def test_the_sample_data_draws_every_chart_without_an_error(self):
        out = self.render(FIXTURE)
        for expected in ("Router coverage", "events per day", "October 2026", "skill and agent use", "coding-router",
                         "kept and handed off tasks kept receipts implementation runs handed off 7 3 14",
                         "claude / needs-context / table",
                         "away decisions per lease", "2025-11-10 05:00 3 2 advisor 1, park 1 codex gpt-6-astra 1 "
                         "2 / 0.60 / 0.75 / 0.90 1 2 1 / 2"):
            self.assertIn(expected, out["text"])
        self.assertNotIn("No data yet", out["text"])
        self.assertGreaterEqual(out["cells"], 28)
        self.assertGreater(out["svg"], 0)

    def test_without_data_the_page_shows_the_empty_state_and_its_skeleton(self):
        out = self.render()
        self.assertIn("No data yet", out["text"])
        self.assertIn("no data:", out["text"])
        self.assertGreaterEqual(out["cells"], 35)

    def test_a_source_with_no_data_shows_its_reason_and_the_rest_still_draws(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["router"] = None
        data["missing"] = {"router": "no session with an edit in this period"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            out = self.render(path)
        self.assertIn("no data: no session with an edit in this period", out["text"])
        self.assertIn("coding-router", out["text"])

    def test_kept_work_shows_even_when_no_dispatch_has_finished(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["delegation"] = None
        data["kept"]["handed_off"] = 1
        data["missing"] = {"delegation": "no finished runs in this period"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            out = self.render(path)
        self.assertIn("kept and handed off tasks kept receipts implementation runs handed off 7 3 1", out["text"])
        self.assertIn("no data: no finished runs in this period", out["text"])

    def judge_data(self, receipts=True):
        data = json.loads(FIXTURE.read_text())
        data["delegation"] = None
        data["judge"] = {"receipts": 3 if receipts else 0, "note": "No receipts were recorded.", "outcome_note": "",
                         "outcome_association": [dict(route_by="judge", runs=4, first_pass=.5, small=True),
                                                 dict(route_by="table", runs=5, first_pass=.6, small=False)]}
        if receipts:
            data["judge"].update(use=[dict(site="route", grader="judge", count=2), dict(site="route", grader="agent", count=1)],
                                 usable_answers=dict(validated=1, calls=2, share=.5),
                                 followed=dict(yes=1, validated=1, share=1))
        return data

    def render_judge(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(data))
            return self.render(path)

    def test_judge_receipts_only_in_overview_tables(self):
        self.assertNotIn("Outcome association", self.render(FIXTURE)["text"])
        self.assertNotIn("Outcome association", self.render()["text"])
        out = self.render_judge(self.judge_data())
        for label in ("Judge", "Use", "Usable answers", "Followed", "Outcome association", "Usable answers 1 2 50%",
                      "Followed 1 1 100%", "judge 4 50%", "table 5 60%", "Not measured: cost, latency and accuracy.",
                      "not proof the judge was right"):
            self.assertIn(label, out["text"])
        self.assertEqual(out["openRings"], 0)
        judge_tables = [m for m in self.marks(out, 'tbl', 'show the data as tables') if m['text'].startswith('Judge')]
        self.assertEqual(len(judge_tables), 4)
        self.assertTrue(all(m['panel'] == 'panel-overview' for m in judge_tables))

    def test_judge_without_receipts_shows_only_association_and_escapes_values(self):
        data = self.judge_data(False)
        out = self.render_judge(data)
        self.assertIn("No receipts were recorded.", out["text"])
        self.assertIn("Outcome association", out["text"])
        self.assertNotIn("Usable answers", out["text"])
        self.assertNotIn("Followed", out["text"])
        attack = "<img src=x onerror=alert(1)>"
        for receipts in (False, True):
            data = self.judge_data(receipts)
            data["judge"]["note"] = attack
            data["judge"]["outcome_association"][0]["route_by"] = attack
            if receipts:
                data["judge"]["use"][0]["site"] = attack
                data["judge"]["use"][0]["grader"] = attack
            out = self.render_judge(data)
            self.assertIn(attack, out["text"])
            self.assertNotIn("img", out["tags"])
            self.assertNotIn("script", out["tags"])

    def sample(self):
        return json.loads(FIXTURE.read_text(encoding="utf-8"))

    # Acceptance 3: fake clock exercises both warning thresholds without new data.
    def freshness_data(self):
        data = self.sample()
        data["generated"] = "2026-11-06T10:00:00Z"
        data["freshness"] = {"built_at": "2026-11-06T10:00:00Z", "latest_event": {
            "codex": "2026-11-06T09:45:00Z", "claude": "2026-11-06T10:00:00Z"},
            "ledger_age_seconds": 120, "quota_age_seconds": 14400}
        return data

    def render_freshness(self, data, scenario=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            path.write_text(json.dumps(data))
            return self.render(path, scenario)

    def test_freshness_line_and_quiet_warning_advance_with_fake_clock(self):
        data = self.freshness_data()
        initial = self.render_freshness(data, {"now": "2026-11-06T10:00:00Z"})
        for value in ("built today 10:00", "Codex: last event today 09:45",
                      "ledger: 2 minutes old", "quota: 240 minutes old"):
            self.assertIn(value, self.footer_text(initial))
        self.assertNotIn("hooks may need trust", self.footer_text(initial))
        self.assertNotIn("it updates while a session runs tools", self.footer_text(initial))
        later = self.render_freshness(data, {"now": "2026-11-06T10:00:00Z", "advance_ms": 65000, "fail": True})
        self.assertIn("Codex: last event today 09:45; hooks may need trust", self.footer_text(later))
        self.assertNotIn("Claude Code: last event today 10:00; hooks may need trust", self.footer_text(later))
        self.assertIn("data is 1 minute old; it updates while a session runs tools", self.footer_text(later))
        self.assertIn("ledger: 3 minutes old", self.footer_text(later))
        self.assertFalse(later["redrawn"])
        quiet = self.render_freshness(data, {"now": "2026-11-06T10:16:00Z"})
        self.assertNotIn("hooks may need trust", self.footer_text(quiet), "no host is active")

    def test_freshness_stale_message_waits_for_visible_tab_and_rechecks_on_return(self):
        data = self.freshness_data()
        hidden = self.render_freshness(data, {"now": "2026-11-06T10:02:00Z", "hidden": True})
        self.assertNotIn("it updates while a session runs tools", self.footer_text(hidden))
        visible = self.render_freshness(data, {"now": "2026-11-06T10:02:00Z", "hidden": True, "reveal": True})
        self.assertIn("data is 2 minutes old; it updates while a session runs tools", self.footer_text(visible))

    def test_freshness_host_and_value_are_text_and_missing_times_are_named(self):
        data = self.freshness_data()
        attack = "<img src=x onerror=alert(1)>"
        data["freshness"].update(built_at=attack, latest_event={attack: attack},
                                 ledger_age_seconds=attack, quota_age_seconds=None)
        out = self.render_freshness(data)
        self.assertGreaterEqual(self.footer_text(out).count(attack), 4)
        self.assertIn("quota: no reading", self.footer_text(out))
        self.assertNotIn("img", out["tags"])
        self.assertNotIn("script", out["tags"])

    def test_a_visible_tab_polls_every_five_seconds_and_redraws_new_numbers(self):
        changed = self.sample()
        changed["sessions"]["with_edits"] = 98765
        out = self.render(FIXTURE, {"next": changed})
        self.assertEqual(out["poll_ms"], [5000])
        self.assertEqual(len(out["loads"]), 1)
        self.assertRegex(out["loads"][0], r"^data\.js\?t=\d+$")
        self.assertTrue(out["redrawn"])
        self.assertIn("with edits 98765", self.footer_text(out))

    def test_a_new_build_with_the_same_numbers_only_updates_the_generated_time(self):
        same = self.sample()
        same["generated"] = "2099-01-01T00:00:00+07:00"
        same["freshness"].update(built_at=same["generated"], ledger_age_seconds=180,
                                 latest_event={"antigravity": same["generated"]})
        out = self.render(FIXTURE, {"next": same, "actions": [dict(scope='footer', tooltip='focus')]})
        self.assertFalse(out["redrawn"])
        self.assertIn('updated 0 min ago', self.marks(out, 'status')[0]['text'])
        self.assertEqual(out['tip']['text'], self.footer_text(out))
        self.assertFalse(out['tip']['hidden'])
        self.assertIn("generated 31 Dec 2098, 17:00", self.footer_text(out))
        self.assertIn("built 31 Dec 2098, 17:00", self.footer_text(out))
        self.assertIn("Antigravity: last event 31 Dec 2098, 17:00", self.footer_text(out))
        self.assertIn("ledger: 3 minutes old", self.footer_text(out))

    def test_a_hidden_tab_loads_nothing(self):
        changed = self.sample()
        changed["sessions"]["with_edits"] = 98765
        out = self.render(FIXTURE, {"hidden": True, "next": changed})
        self.assertEqual(out["loads"], [])
        self.assertNotIn("98765", out["text"])

    def test_a_failed_load_keeps_the_page_and_the_next_poll_tries_again(self):
        out = self.render(FIXTURE, {"fail": True, "ticks": 2})
        self.assertEqual(len(out["loads"]), 2)
        self.assertFalse(out["redrawn"])
        self.assertIn("coding-router", out["text"])

    def test_the_empty_page_draws_the_data_once_it_arrives(self):
        out = self.render(None, {"next": self.sample()})
        self.assertNotIn("No data yet", out["text"])
        self.assertIn("coding-router", out["text"])


if __name__ == "__main__":
    unittest.main()
