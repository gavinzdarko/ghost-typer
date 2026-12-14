"""Browser timing summaries and exported profiles use the numeric median."""
import json

import pytest

from test_core_browser_capture import run


@pytest.mark.parametrize('samples,expected', [
    ([100, 900], 500), ([900, 100, 300, 500], 400),
    ([900, 100, 300], 300), ([125], 125), ([0, 100], 50),
])
@pytest.mark.parametrize('page', ['index.html', 'freeform.html'])
def test_timing_summary_and_export_medians_agree(page, samples, expected):
    setup = f'const samples = {json.dumps(samples)};'
    if page == 'index.html':
        assertions = f"""
ikiValues.push(...samples);
backspaceTimings.push(...samples);
showSummary();
const data = buildConfigJSON();
assert.equal(data.measured_data.iki.median_ms, {expected});
assert.equal(data.measured_data.backspace.median_delay_ms, {expected});
assert.ok(element('iki-table').innerHTML.includes('<td>Median</td><td>{expected} ms</td>'));
assert.ok(element('backspace-table').innerHTML.includes('<td>Median BS Delay</td><td>{expected} ms</td>'));
assert.deepEqual(ikiValues, samples);
assert.deepEqual(backspaceTimings, samples);
"""
    else:
        assertions = f"""
ikis.push(...samples);
bsIkis.push(...samples);
started = true;
showResults();
const data = buildJSON();
assert.equal(data.iki.median, {expected});
assert.equal(data.backspace_delay.median, {expected});
assert.ok(element('t-iki').innerHTML.includes('<td>Median</td><td>{expected}ms</td>'));
assert.ok(element('t-bs').innerHTML.includes('<td>Median BS delay</td><td>{expected}ms</td>'));
assert.deepEqual(ikis, samples);
assert.deepEqual(bsIkis, samples);
"""
    run(page, setup + assertions)


@pytest.mark.parametrize('page', ['index.html', 'freeform.html'])
def test_empty_timing_medians_keep_existing_fallbacks(page):
    run(page, """
showSummary();
const data = buildConfigJSON();
assert.equal(data.measured_data.iki.median_ms, 200);
assert.equal(data.measured_data.backspace.median_delay_ms, 50);
assert.ok(element('iki-table').innerHTML.includes('<td>Median</td><td>0 ms</td>'));
""" if page == 'index.html' else """
started = true;
showResults();
const data = buildJSON();
assert.equal(data.iki.median, 0);
assert.equal(data.backspace_delay.median, 0);
assert.ok(element('t-iki').innerHTML.includes('<td>Median</td><td>0ms</td>'));
""")
