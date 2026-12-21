# syntax=docker/dockerfile:1.9
# This is the testing image. It takes a finished Odoo image and adds what Odoo's test runner
# needs to drive a browser and record it. It runs your tests and tours, writes everything
# that happened to a folder, and exits with the result.
#
# It works on this image and on any image built from it, so you test exactly what you ship:
#
# docker build --build-arg ODOO_IMAGE=ghcr.io/adomi-io/odoo:19.0 -t odoo-testing src/testing

# The image we are going to test
ARG ODOO_IMAGE=ghcr.io/adomi-io/odoo:19.0

FROM ${ODOO_IMAGE}

# Options to fetch Chrome for Testing
# The version is pinned so a browser update can not break a test run
# You can find the latest versions at https://googlechromelabs.github.io/chrome-for-testing/
ARG CHROME_VERSION=159.0.8154.112

ARG CHROME_AMD64_SHA256=6b10f4a9d82f26bff4c2ad4884f3ff955245de7cd8c9ec0745eee485fdd2f4eb
ARG CHROME_ARM64_SHA256=e843c235a8544e90d5db31d8113d49b3cffc40e57e3701280791a455c2994b5d

# Get the build-type, amd64 or arm64
ARG TARGETARCH

# Use /bin/bash and fail on pipeline errors (-o pipefail) for subsequent commands
# We also enable -e to exit on the first error and -u to catch unset vars
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

# Set user to root so we can install the browser
USER root

# Install the shared libraries Chrome needs to run without a display.
# We also add unzip for the Chrome archive, and ffmpeg, which Odoo uses
# to turn the frames of a tour into a video
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-liberation \
        libasound2t64 \
        libatk-bridge2.0-0t64 \
        libatk1.0-0t64 \
        libatspi2.0-0t64 \
        libcairo2 \
        libcups2t64 \
        libdbus-1-3 \
        libdrm2 \
        libgbm1 \
        libnspr4 \
        libnss3 \
        libpango-1.0-0 \
        libx11-6 \
        libxcb1 \
        libxcomposite1 \
        libxdamage1 \
        libxext6 \
        libxfixes3 \
        libxkbcommon0 \
        libxrandr2 \
        unzip; \
    rm -rf /var/lib/apt/lists/*

# This will get the target architecture and automate the download of
# Chrome based on the builds target architecture, confirm
# its validity based on its checksum, and unpack it to /opt/chrome
RUN case "${TARGETARCH}" in \
      amd64) PLATFORM=linux64;     SHA="$CHROME_AMD64_SHA256" ;; \
      arm64) PLATFORM=linux-arm64; SHA="$CHROME_ARM64_SHA256" ;; \
      *) echo "Unsupported arch: ${TARGETARCH}"; exit 1 ;; \
    esac; \
    url="https://storage.googleapis.com/chrome-for-testing-public/${CHROME_VERSION}/${PLATFORM}/chrome-${PLATFORM}.zip"; \
    echo "Downloading: $url"; \
    curl -fSL \
      --retry 5 \
      --retry-all-errors \
      --connect-timeout 60 \
      -o /tmp/chrome.zip "$url"; \
    echo "${SHA}  /tmp/chrome.zip" | sha256sum -c -; \
    unzip -q /tmp/chrome.zip -d /tmp/chrome; \
    mv "/tmp/chrome/chrome-${PLATFORM}" /opt/chrome; \
    rm -rf /tmp/chrome.zip /tmp/chrome

# Install the Python packages the test runner uses
#
# websocket-client is how Odoo talks to Chrome. Without it, Odoo skips every browser test
# coverage measures which lines of your code the tests ran
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install \
      websocket-client \
      coverage

# Copy the test command into the container.
# This is what runs when the container starts
COPY --chmod=755 odoo-testing /usr/local/bin/odoo-testing

# Copy the test runner. This starts Odoo, keeps track of each test,
# and keeps the video of each tour
COPY run.py /opt/odoo-testing/run.py

# Everything a test run produces goes into this folder.
# Mount a volume here to keep the output after the container exits
RUN mkdir -p /volumes/tests \
 && chown ubuntu:ubuntu /volumes/tests

# Tell Odoo's test runner where to find the browser
ENV ODOO_BROWSER_BIN="/opt/chrome/chrome"

# Testing options
# If you set these, these values are baked into the container.
# This means they will be the default if no other environment variable is specified at run-time.
#
# TESTS_OUTPUT is where the log, the results, the screenshots and the videos go
# TESTS_DATABASE is the database the tests run on. It is created if it does not exist
# TESTS_INSTALL is a comma-separated list of modules to install before testing
# TESTS_UPDATE is a comma-separated list of modules to update before testing
# TESTS_TAGS picks the tests to run, in Odoo's --test-tags format. Leave it empty to run everything
# TESTS_RECORD is all to record every tour, failed to keep the failed ones, or none
# TESTS_VIDEO_CODEC is h264 so videos play in a browser, or source to keep Odoo's lossless H.265
ENV TESTS_OUTPUT="/volumes/tests" \
    TESTS_DATABASE="" \
    TESTS_INSTALL="" \
    TESTS_UPDATE="" \
    TESTS_TAGS="" \
    TESTS_RECORD="all" \
    TESTS_VIDEO_CODEC="h264"

# Coverage options
# Set TESTS_COVERAGE to true to measure code coverage while the tests run.
#
# TESTS_COVERAGE_SOURCE is a comma-separated list of folders to measure
# TESTS_COVERAGE_OMIT is a comma-separated list of file patterns to leave out
ENV TESTS_COVERAGE="false" \
    TESTS_COVERAGE_SOURCE="/volumes/addons" \
    TESTS_COVERAGE_OMIT="*/tests/*,*/__manifest__.py"

# Turn off the health check from the image underneath.
# It makes requests to Odoo while the tests are running, which can break them
HEALTHCHECK NONE

# Switch back to the non-root user
USER ubuntu

# Run the tests instead of the Odoo server
CMD ["odoo-testing"]
