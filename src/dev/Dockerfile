# syntax=docker/dockerfile:1.9
# This is the development image. It takes a finished Odoo image and adds some helpful tools
# for writing code: live reload, a debugger and a nicer shell.
#
# It works on this image and on any image built from it, so your own downstream image
# can have a development version too:
#
# docker build --build-arg ODOO_IMAGE=ghcr.io/adomi-io/odoo:18.0 -t odoo-dev src/dev

# The image we are adding the development tools to
ARG ODOO_IMAGE=ghcr.io/adomi-io/odoo:18.0

FROM ${ODOO_IMAGE}

# Use /bin/bash and fail on pipeline errors (-o pipefail) for subsequent commands
# We also enable -e to exit on the first error and -u to catch unset vars
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

# Set user to root so we can install packages
USER root

# Install a pager, an editor and ps, which are handy when you jump into the container
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        less \
        nano \
        procps; \
    rm -rf /var/lib/apt/lists/*

# Install some Python packages that are helpful during development
#
# watchdog restarts Odoo when a Python file changes (--dev=reload)
# debugpy lets your IDE attach to your Odoo instance
# ipython gives odoo-bin shell a better prompt
# ipdb is what breakpoint() opens
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install \
      watchdog \
      debugpy \
      ipython \
      ipdb

# Copy the development launcher into the container.
# This starts Odoo under the debugger when DEV_DEBUGGER is set to true
COPY --chmod=755 odoo-dev /usr/local/bin/odoo-dev

# Point odoo-bin at the launcher.
# odoo-bin is a symlink to /odoo/odoo-bin, so we replace the link instead of copying over it
RUN ln -sf /usr/local/bin/odoo-dev /usr/local/bin/odoo-bin

# Development defaults
# If you set these, these values are baked into the container.
# This means they will be the default if no other environment variable is specified at run-time.
#
# ODOO_DEV turns on reload, and reads views and templates from disk. The launcher passes it to Odoo as --dev
# ODOO_WORKERS is 0 because reload and breakpoints need a single process
# ODOO_LIMIT_TIME_CPU and ODOO_LIMIT_TIME_REAL let a request sit on a breakpoint for an hour
# PYTHONBREAKPOINT makes breakpoint() open ipdb
ENV ODOO_DEV="all" \
    ODOO_WORKERS="0" \
    ODOO_LIMIT_TIME_CPU="3600" \
    ODOO_LIMIT_TIME_REAL="3600" \
    PYTHONBREAKPOINT="ipdb.set_trace"

# Debugger options
# Set DEV_DEBUGGER to true to start Odoo under debugpy.
# Set DEV_DEBUGGER_WAIT to true to hold Odoo until your IDE attaches
ENV DEV_DEBUGGER="false" \
    DEV_DEBUGGER_HOST="0.0.0.0" \
    DEV_DEBUGGER_PORT="5678" \
    DEV_DEBUGGER_WAIT="false"

# Expose the debugger
EXPOSE 5678

# Switch back to the non-root user
USER ubuntu
