#!/usr/bin/env bash

# Configuration options for this script
export TESTS_ODOO_IMAGE=${TESTS_ODOO_IMAGE:-"ghcr.io/adomi-io/odoo:18.0"}
export TESTS_DEV_IMAGE_TAG=${TESTS_DEV_IMAGE_TAG:-"odoo-dev-testing-image"}
export TESTS_TESTING_IMAGE_TAG=${TESTS_TESTING_IMAGE_TAG:-"odoo-testing-testing-image"}
export TESTS_WORKDIR=${TESTS_WORKDIR:-"../src"}
export TESTS_SKIP_BUILD=${TESTS_SKIP_BUILD:-"false"}

export TESTS_POSTGRES_IMAGE=${TESTS_POSTGRES_SERVER_VERSION:-"postgres:17"}
export TESTS_ODOO_CONTAINER_NAME=${TESTS_ODOO_CONTAINER_NAME:-"odoo_variant_testing_container"}
export TESTS_POSTGRES_CONTAINER_NAME=${TESTS_POSTGRES_CONTAINER_NAME:-"${TESTS_ODOO_CONTAINER_NAME}_db"}

export TESTS_DB_HOST=${TESTS_DB_HOST:-"${TESTS_POSTGRES_CONTAINER_NAME}"}
export TESTS_DB_USER=${TESTS_DB_USER:-"odoo"}
export TESTS_DB_PASSWORD=${TESTS_DB_PASSWORD:-"odoo"}
export TESTS_DATABASE=${TESTS_DATABASE:-"testing"}

# A short tour from Odoo itself, so the browser has a real page to record
export TESTS_ADDONS=${TESTS_ADDONS:-"web"}
export TESTS_TEST_TAGS=${TESTS_TEST_TAGS:-"/web:TestUserSwitch"}

# Measure coverage of the addon the tour belongs to, so we can check the reports
export TESTS_COVERAGE_SOURCE=${TESTS_COVERAGE_SOURCE:-"/odoo/addons/web"}

# Where the testing image writes its output. We read it back to check the run
export TESTS_OUTPUT_DIR=${TESTS_OUTPUT_DIR:-"$(mktemp -d)"}

# How long to wait for Odoo to start under the debugger
export TESTS_DEBUGGER_TIMEOUT=${TESTS_DEBUGGER_TIMEOUT:-"60"}

# Ensure we do not have any lingering containers
docker rm -f "${TESTS_ODOO_CONTAINER_NAME}" "${TESTS_POSTGRES_CONTAINER_NAME}" 2>/dev/null || true

# Optionally skip building the images
if [ "${TESTS_SKIP_BUILD}" != "true" ]; then
  # Build the development image
  docker build -t "${TESTS_DEV_IMAGE_TAG}" \
    --build-arg ODOO_IMAGE="${TESTS_ODOO_IMAGE}" \
    "${TESTS_WORKDIR}/dev"

  BUILD_EXIT_CODE=$?

  if [ $BUILD_EXIT_CODE -ne 0 ]; then
    echo "Development image build failed (exit code $BUILD_EXIT_CODE)"
    exit $BUILD_EXIT_CODE
  fi

  # Build the testing image
  docker build -t "${TESTS_TESTING_IMAGE_TAG}" \
    --build-arg ODOO_IMAGE="${TESTS_ODOO_IMAGE}" \
    "${TESTS_WORKDIR}/testing"

  BUILD_EXIT_CODE=$?

  if [ $BUILD_EXIT_CODE -ne 0 ]; then
    echo "Testing image build failed (exit code $BUILD_EXIT_CODE)"
    exit $BUILD_EXIT_CODE
  fi
else
  echo "Skipping image build as SKIP_BUILD is set to true."
fi

# Start the database as a daemon
docker run -d \
  --name "${TESTS_POSTGRES_CONTAINER_NAME}" \
  -e POSTGRES_USER="${TESTS_DB_USER}" \
  -e POSTGRES_PASSWORD="${TESTS_DB_PASSWORD}" \
  -e POSTGRES_DB="postgres" \
  -e POSTGRES_INITDB_ARGS="--locale=en_US.utf8 --lc-collate=C --lc-ctype=en_US.utf8" \
  "${TESTS_POSTGRES_IMAGE}"

# Wait for the postgres database to start
while ! docker inspect -f '{{.State.Running}}' "${TESTS_POSTGRES_CONTAINER_NAME}" | grep true > /dev/null; do
  echo "Waiting for ${TESTS_POSTGRES_CONTAINER_NAME} to be running..."
  sleep 1
done

# Stop everything we started
cleanup() {
  docker rm -f "${TESTS_ODOO_CONTAINER_NAME}" "${TESTS_POSTGRES_CONTAINER_NAME}" > /dev/null 2>&1 || true
}

####
# Testing image
####

# The container runs as a non-root user, and it has to be able to write
# to the folder we read back afterwards
chmod 777 "${TESTS_OUTPUT_DIR}"

# Run a tour in the testing image
docker run \
  --name "${TESTS_ODOO_CONTAINER_NAME}" \
  --link "${TESTS_POSTGRES_CONTAINER_NAME}:${TESTS_POSTGRES_CONTAINER_NAME}" \
  -v "${TESTS_OUTPUT_DIR}":/volumes/tests \
  -e ODOO_DB_HOST="${TESTS_DB_HOST}" \
  -e ODOO_DB_PORT="${TESTS_DB_PORT:-5432}" \
  -e ODOO_DB_USER="${TESTS_DB_USER:-odoo}" \
  -e ODOO_DB_PASSWORD="${TESTS_DB_PASSWORD:-odoo}" \
  -e ODOO_ADDONS_PATH="${TESTS_ADDONS_PATH:-/odoo/addons,/odoo/odoo/addons}" \
  -e TESTS_DATABASE="${TESTS_DATABASE}" \
  -e TESTS_INSTALL="${TESTS_ADDONS}" \
  -e TESTS_TAGS="${TESTS_TEST_TAGS}" \
  -e TESTS_COVERAGE="true" \
  -e TESTS_COVERAGE_SOURCE="${TESTS_COVERAGE_SOURCE}" \
  --rm "${TESTS_TESTING_IMAGE_TAG}"

# Capture the exit code of the last command
TEST_EXIT_CODE=$?

if [ $TEST_EXIT_CODE -ne 0 ]; then
  echo "Testing image failed (exit code $TEST_EXIT_CODE)"
  cleanup
  exit $TEST_EXIT_CODE
fi

# Make sure the run left its files behind
for output_file in odoo.log results.json junit.xml coverage.xml coverage/index.html; do
  if [ ! -s "${TESTS_OUTPUT_DIR}/${output_file}" ]; then
    echo "Testing image did not write ${output_file}"
    cleanup
    exit 1
  fi
done

# Make sure the tour ran, passed, and left a video behind
python3 - "${TESTS_OUTPUT_DIR}" <<'PYTHON'
import json
import os
import sys

output_dir = sys.argv[1]

with open(os.path.join(output_dir, 'results.json')) as results_file:
    report = json.load(results_file)

recordings = [
    recording
    for entry in report['results']
    for recording in entry['recordings']
]

if report['tests'] == 0:
    sys.exit("No tests ran")

if report['failed'] or report['errors']:
    sys.exit(f"Tests failed: {report['failed']} failed, {report['errors']} errors")

if not recordings:
    sys.exit("No tours were recorded")

if not report['coverage']:
    sys.exit("No code coverage was measured")

for recording in recordings:
    if not os.path.getsize(os.path.join(output_dir, recording)):
        sys.exit(f"Recording is empty: {recording}")

print(f"{report['passed']} passed, {len(recordings)} recorded, {report['coverage']}% covered")
PYTHON

RESULTS_EXIT_CODE=$?

if [ $RESULTS_EXIT_CODE -ne 0 ]; then
  echo "Testing image results are wrong (exit code $RESULTS_EXIT_CODE)"
  cleanup
  exit $RESULTS_EXIT_CODE
fi

####
# Development image
####

# Make sure the development tools are installed
docker run \
  --rm "${TESTS_DEV_IMAGE_TAG}" \
  python -c "import debugpy, ipdb, IPython, watchdog"

TOOLS_EXIT_CODE=$?

if [ $TOOLS_EXIT_CODE -ne 0 ]; then
  echo "Development image is missing its tools (exit code $TOOLS_EXIT_CODE)"
  cleanup
  exit $TOOLS_EXIT_CODE
fi

# Start Odoo under the debugger as a daemon
docker run -d \
  --name "${TESTS_ODOO_CONTAINER_NAME}" \
  --link "${TESTS_POSTGRES_CONTAINER_NAME}:${TESTS_POSTGRES_CONTAINER_NAME}" \
  -e ODOO_DB_HOST="${TESTS_DB_HOST}" \
  -e ODOO_DB_PORT="${TESTS_DB_PORT:-5432}" \
  -e ODOO_DB_USER="${TESTS_DB_USER:-odoo}" \
  -e ODOO_DB_PASSWORD="${TESTS_DB_PASSWORD:-odoo}" \
  -e ODOO_DB_NAME="${TESTS_DATABASE}" \
  -e ODOO_ADDONS_PATH="${TESTS_ADDONS_PATH:-/odoo/addons,/odoo/odoo/addons}" \
  -e DEV_DEBUGGER="true" \
  "${TESTS_DEV_IMAGE_TAG}"

# Wait for Odoo and the debugger to both answer
DEBUGGER_EXIT_CODE=1
DEBUGGER_WAITED=0

while [ $DEBUGGER_WAITED -lt "${TESTS_DEBUGGER_TIMEOUT}" ]; do
  docker exec "${TESTS_ODOO_CONTAINER_NAME}" /bin/bash -c \
    'curl -fsS -o /dev/null http://127.0.0.1:8069/web/health && (exec 3<>/dev/tcp/127.0.0.1/5678)' \
    2>/dev/null

  DEBUGGER_EXIT_CODE=$?

  if [ $DEBUGGER_EXIT_CODE -eq 0 ]; then
    break
  fi

  echo "Waiting for Odoo to start under the debugger..."
  sleep 1

  DEBUGGER_WAITED=$((DEBUGGER_WAITED + 1))
done

if [ $DEBUGGER_EXIT_CODE -ne 0 ]; then
  docker logs --tail 40 "${TESTS_ODOO_CONTAINER_NAME}"
  echo "Development image did not start under the debugger (exit code $DEBUGGER_EXIT_CODE)"
  cleanup
  exit $DEBUGGER_EXIT_CODE
fi

# Cleanup our mess
cleanup

# Everything passed!
echo "All tests passed successfully."
