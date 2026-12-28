#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
conn.py
-------------------------------------------------------------------
Shared connection setup. Import this before creating any Neo4j driver.

TLS NOTE (this cost an hour, so it is written down):

Connecting to Aura with neo4j+s:// failed on this machine with

    SSLCertVerificationError: self-signed certificate in certificate chain

but neo4j+ssc:// worked. The difference between the two schemes is only
whether the certificate chain is verified, so the instance was fine and the
trust store was not.

Diagnosis: Python on Windows builds its default trust store from the Windows
certificate store, which here loaded just 44 roots and could not chain Aura's
certificate (issued by SSL.com). certifi's bundle verified it correctly and
showed a genuine issuer, which also rules out TLS interception.

The fix is to point OpenSSL at certifi's bundle. Verification stays FULLY ON.
Switching to neo4j+ssc:// would also have "worked", by turning verification
off -- that is a security downgrade, not a fix, and it would have been an
odd thing to ship in a project whose point is that security belongs in the
data layer rather than in good intentions.
"""

import os

import certifi
from dotenv import load_dotenv

# Must be set before the first SSL context is created, i.e. before any driver
# connects -- hence at import time rather than inside a function.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())


def load_env():
    """Load .env from the directory this package lives in."""
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


def neo4j_kwargs() -> dict:
    """Connection kwargs for Neo4jGraph.

    `database` is not optional in practice: current Aura names the database
    after the instance id, while Neo4jGraph would otherwise default to
    "neo4j" and fail to find it."""
    return dict(
        url=os.getenv("NEO4J_URI"),
        username=os.getenv("NEO4J_USERNAME"),
        password=os.getenv("NEO4J_PASSWORD"),
        database=os.getenv("NEO4J_DATABASE", "neo4j"),
    )
