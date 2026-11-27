# One image for both services: Escargot (the MSN server) and the torii-msn site, which uses
# Escargot's own models and password hashing to make accounts.
#
# Escargot: gitlab.com/escargot-chat/server (CC BY-NC 4.0), at its last code change (2021-03), with
# our patches in escargot/patches. Python 3.9 and the libraries of its time: its requirements.txt pins
# nothing, and today's SQLAlchemy/aiohttp break it. python-dateutil is missing from its requirements.
# HLL 1.3.1: 2.x dropped set_registers, so saved stats crashed Escargot at the next start.
FROM python:3.9-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir \
    "aiohttp==3.7.4.post0" "sqlalchemy==1.3.23" "lxml==4.9.3" "jinja2==2.11.3" "MarkupSafe==1.1.1" \
    "pillow==9.5.0" "cryptography==3.4.8" pytz "python-dateutil==2.8.1" "HLL==1.3.1" funcli \
    "git+https://gitlab.com/valtron/sqlaltery.git@v0.1.0" "git+https://gitlab.com/valtron/devtls.git@0.3.0"

ARG ESCARGOT_COMMIT=9cddb9cfad3e9b09b483527798d7ac37533422a3
# The host clients reach us at: everything Escargot names its own site for points here (escargot/rebrand.py).
ARG MSN_HOST
# Torii's website, for the text ads.
ARG OSU_URL
COPY escargot/patches /tmp/patches
COPY escargot/rebrand.py /tmp/rebrand.py
# Our tabs down the side of the contact list (MSN 6 to WLM 2009): Torii Today, Top Plays, Help.
COPY escargot/tabs.xml /tmp/tabs.xml
# The one-line ads in Messenger's chat window (MSN 6 to WLM 2009), one picked at random each time.
COPY escargot/textads.json /tmp/textads.json
RUN test -n "$MSN_HOST" && test -n "$OSU_URL" \
    && git clone -q https://gitlab.com/escargot-chat/server.git /app \
    && cd /app && git checkout -q "$ESCARGOT_COMMIT" \
    && git apply /tmp/patches/*.patch \
    && cp /tmp/tabs.xml front/msn/tmpl/tabs.xml \
    && cp /tmp/textads.json front/msn/etc/textads.json \
    && python /tmp/rebrand.py "$MSN_HOST" "$OSU_URL" \
    && rm -rf .git /tmp/patches /tmp/rebrand.py /tmp/tabs.xml /tmp/textads.json
COPY escargot/torii_online.py /app/front/torii_online.py

COPY patcher /patcher
COPY web /web

WORKDIR /app
ENV PYTHONPATH=/app:/web PYTHONUNBUFFERED=1
CMD ["python", "run_all.py"]
