#!/usr/bin/env python3
"""
This runs odoo-bin with the test runner reporting to files.

Out of the box, Odoo only logs the outcome of each test, and it throws away the recording
of a tour when the tour passes. This script wraps the classes Odoo uses for both before
Odoo starts, so a test run leaves a results file, a JUnit file, and a named video of each tour
in the output folder. It can also measure code coverage while the tests run.

Nothing in the Odoo source is changed. Take a look at odoo/tests/result.py and
odoo/tests/common.py to see the classes we are wrapping.
"""
import atexit
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import traceback
from xml.etree import ElementTree

# Load options from the env
OUTPUT = os.getenv('TESTS_OUTPUT', '/volumes/tests')
RECORD = os.getenv('TESTS_RECORD', 'all')
VIDEO_CODEC = os.getenv('TESTS_VIDEO_CODEC', 'h264')
COVERAGE = os.getenv('TESTS_COVERAGE', 'false') == 'true'
COVERAGE_SOURCE = os.getenv('TESTS_COVERAGE_SOURCE', '/volumes/addons')
COVERAGE_OMIT = os.getenv('TESTS_COVERAGE_OMIT', '*/tests/*,*/__manifest__.py')

COVERAGE_DATA_FILE = '.coverage'
COVERAGE_XML_FILE = 'coverage.xml'
COVERAGE_HTML_DIR = 'coverage'

# Start measuring before Odoo is imported, so the lines that run when an addon loads are counted
coverage_run = None

if COVERAGE:
    import coverage

    coverage_run = coverage.Coverage(
        data_file=os.path.join(OUTPUT, COVERAGE_DATA_FILE),
        source=[path for path in COVERAGE_SOURCE.split(',') if path],
        omit=[pattern for pattern in COVERAGE_OMIT.split(',') if pattern]
    )

    coverage_run.start()

# Odoo is a source folder in the image, not an installed package,
# so we need to add it to the path before we can import it
ODOO_PATH = os.getenv('TESTS_ODOO_PATH', '/odoo')

sys.path.insert(0, ODOO_PATH)

import odoo.cli  # noqa: E402
from odoo.tests import common, result  # noqa: E402

_logger = logging.getLogger('odoo.tests.testing')

RECORD_ALL = 'all'
VIDEO_CODEC_H264 = 'h264'

OUTCOME_PASSED = 'passed'
OUTCOME_FAILED = 'failed'
OUTCOME_ERROR = 'error'
OUTCOME_SKIPPED = 'skipped'

RESULTS_FILE = 'results.json'
JUNIT_FILE = 'junit.xml'

# Every test that ran, keyed by its id, in the order it started
tests = {}


####
# Outcomes
####
def get_test(test):
    """
    Get the entry for a test, and create it the first time we see the test.

    A subtest is tracked on the test it belongs to, so each test has its own entry.
    """
    test_case = getattr(test, 'test_case', test)

    try:
        test_id = test_case.id()
    except Exception:
        test_id = str(test_case)

    if test_id not in tests:
        tests[test_id] = {
            'id': test_id,
            'module': getattr(test_case, 'test_module', None) or '',
            'class': f"{type(test_case).__module__}.{type(test_case).__qualname__}",
            'name': getattr(test_case, '_testMethodName', str(test_case)),
            'outcome': OUTCOME_PASSED,
            'seconds': 0.0,
            'message': '',
            'recordings': [],
            'started': time.time(),
        }

    return tests[test_id]


def set_problem(test, outcome, err):
    """
    Mark a test as failed or errored, and keep its traceback.
    """
    entry = get_test(test)

    entry['outcome'] = outcome
    entry['message'] = ''.join(traceback.format_exception(*err)) if err else ''


def patch_results():
    """
    Wrap Odoo's test result, so we track each outcome as Odoo logs it.
    """
    start_test = result.OdooTestResult.startTest
    stop_test = result.OdooTestResult.stopTest
    add_error = result.OdooTestResult.addError
    add_failure = result.OdooTestResult.addFailure
    add_skip = result.OdooTestResult.addSkip

    def startTest(self, test):
        get_test(test)['started'] = time.time()

        return start_test(self, test)

    def stopTest(self, test):
        entry = get_test(test)

        entry['seconds'] = round(time.time() - entry['started'], 3)

        return stop_test(self, test)

    def addError(self, test, err):
        # Odoo retries some tests, a soft failure is not the final outcome
        if not self._soft_fail:
            set_problem(test, OUTCOME_ERROR, err)

        return add_error(self, test, err)

    def addFailure(self, test, err):
        if not self._soft_fail:
            set_problem(test, OUTCOME_FAILED, err)

        return add_failure(self, test, err)

    def addSkip(self, test, reason):
        entry = get_test(test)

        entry['outcome'] = OUTCOME_SKIPPED
        entry['message'] = str(reason)

        return add_skip(self, test, reason)

    result.OdooTestResult.startTest = startTest
    result.OdooTestResult.stopTest = stopTest
    result.OdooTestResult.addError = addError
    result.OdooTestResult.addFailure = addFailure
    result.OdooTestResult.addSkip = addSkip


####
# Recordings
####
def encode_for_browsers(video):
    """
    Re-encode a recording as H.264, so it plays in a browser.

    Odoo writes lossless H.265. Those files are large, and most browsers will not play them.
    """
    ffmpeg = shutil.which('ffmpeg')

    if not ffmpeg:
        return

    encoded = video.with_suffix('.h264.mp4')

    # Odoo limits its own memory, and ffmpeg inherits the limit.
    # Use Odoo's helper to lift it, otherwise the encoder runs out of memory
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-loglevel", "warning",
                "-i", str(video),
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(encoded)
            ],
            preexec_fn=common._preexec,
            check=True
        )
    except (OSError, subprocess.CalledProcessError):
        _logger.warning("Unable to re-encode %s, keeping the original", video)

        encoded.unlink(missing_ok=True)

        return

    encoded.replace(video)


def name_recording(screencaster):
    """
    Rename the video Odoo wrote after the test it shows, and add it to the test.

    Odoo names a video after the time it started, which tells you nothing about what is in it.
    """
    frames_dir = getattr(screencaster, 'frames_dir', None)

    # Nothing to do if we are not recording
    if frames_dir is None:
        return

    video = frames_dir.with_suffix('.mp4')

    if not video.is_file():
        return

    entry = get_test(screencaster.browser.test_case)

    # A test can open the browser more than once, so number the videos after the first
    count = len(entry['recordings']) + 1
    suffix = '' if count == 1 else f"-{count}"
    named_video = video.with_name(f"{entry['id']}{suffix}.mp4")

    video.replace(named_video)

    if VIDEO_CODEC == VIDEO_CODEC_H264:
        encode_for_browsers(named_video)

    entry['recordings'].append(os.path.relpath(named_video, OUTPUT))


def patch_recordings():
    """
    Keep the recording of every tour, and name each video after its test.

    Odoo only saves a recording when the tour fails. We save a passing tour as soon as
    its script is done, while the browser is still open.
    """
    wait_code_ok = common.ChromeBrowser._wait_code_ok
    screencaster_exit = common.Screencaster.__exit__

    def _wait_code_ok(self, *args, **kwargs):
        try:
            code_ok = wait_code_ok(self, *args, **kwargs)

            if RECORD == RECORD_ALL:
                self.screencaster.save()

            return code_ok
        finally:
            name_recording(self.screencaster)

    def __exit__(self, exc_type, exc_val, exc_tb):
        # The browser is already closed here, so telling it to stop recording can fail
        try:
            return screencaster_exit(self, exc_type, exc_val, exc_tb)
        except common.websocket.WebSocketConnectionClosedException:
            self.stopped = True

            shutil.rmtree(self.frames_dir, ignore_errors=True)

    common.ChromeBrowser._wait_code_ok = _wait_code_ok
    common.Screencaster.__exit__ = __exit__


####
# Reports
####
def count_outcome(outcome):
    return len([entry for entry in tests.values() if entry['outcome'] == outcome])


def write_results(entries, coverage_percent):
    report = {
        'tests': len(entries),
        'passed': count_outcome(OUTCOME_PASSED),
        'failed': count_outcome(OUTCOME_FAILED),
        'errors': count_outcome(OUTCOME_ERROR),
        'skipped': count_outcome(OUTCOME_SKIPPED),
        'coverage': coverage_percent,
        'results': entries,
    }

    with open(os.path.join(OUTPUT, RESULTS_FILE), 'w') as results_file:
        json.dump(report, results_file, indent=2)


def write_junit(entries):
    test_suite = ElementTree.Element(
        'testsuite',
        {
            'name': 'odoo',
            'tests': str(len(entries)),
            'failures': str(count_outcome(OUTCOME_FAILED)),
            'errors': str(count_outcome(OUTCOME_ERROR)),
            'skipped': str(count_outcome(OUTCOME_SKIPPED)),
            'time': str(round(sum(entry['seconds'] for entry in entries), 3)),
        }
    )

    for entry in entries:
        test_case = ElementTree.SubElement(
            test_suite,
            'testcase',
            {
                'classname': entry['class'],
                'name': entry['name'],
                'time': str(entry['seconds']),
            }
        )

        if entry['outcome'] == OUTCOME_SKIPPED:
            ElementTree.SubElement(
                test_case,
                'skipped',
                {
                    'message': entry['message'],
                }
            )

        if entry['outcome'] in (OUTCOME_FAILED, OUTCOME_ERROR):
            tag = 'failure' if entry['outcome'] == OUTCOME_FAILED else 'error'

            problem = ElementTree.SubElement(test_case, tag)
            problem.text = entry['message']

    ElementTree.ElementTree(test_suite).write(
        os.path.join(OUTPUT, JUNIT_FILE),
        encoding='utf-8',
        xml_declaration=True
    )


def write_coverage():
    """
    Write the coverage reports, and return the percent of lines the tests ran.

    The XML report is in the Cobertura format, which most CI systems and coverage services read.
    The HTML report lets you browse your code and see which lines were missed.
    """
    if coverage_run is None:
        return None

    coverage_run.stop()
    coverage_run.save()

    # Coverage raises if none of the source files were loaded during the run
    try:
        coverage_run.xml_report(outfile=os.path.join(OUTPUT, COVERAGE_XML_FILE))

        coverage_percent = coverage_run.html_report(directory=os.path.join(OUTPUT, COVERAGE_HTML_DIR))
    except coverage.exceptions.CoverageException as e:
        _logger.warning("Unable to write the coverage reports: %s", e)

        return None

    return round(coverage_percent, 2)


def write_reports():
    """
    Write the results file, the JUnit file, and the coverage reports.

    This runs when the process exits, so the reports are written however Odoo stopped.
    """
    coverage_percent = write_coverage()

    # The start time is only used to work out how long a test took
    entries = [
        {key: value for key, value in entry.items() if key != 'started'}
        for entry in tests.values()
    ]

    write_results(entries, coverage_percent)
    write_junit(entries)


if __name__ == '__main__':
    patch_results()
    patch_recordings()

    atexit.register(write_reports)

    # Odoo reads its options from the second argument on, the same as it does under odoo-bin
    sys.argv[0] = 'odoo-bin'

    odoo.cli.main()
