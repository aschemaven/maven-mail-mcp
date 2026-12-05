#
# Copyright 2026 The Apache Software Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Tests for placeholder message-id stability."""

import email
import os
import pathlib
import subprocess
import sys

import mail_mcp
from mail_mcp.parsers.email_parser import EmailParser

# A message without a Message-ID header, which forces a generated id.
RAW_WITHOUT_MESSAGE_ID = (
    "From: Vincent Massol <vmassol@pivolis.com>\n"
    "Subject: RE: [ANN] Maven Clover Plugin 1.8 released\n"
    "Date: Tue, 08 Mar 2005 18:18:36 +0000\n"
    "\n"
    "Body text.\n"
)

CHILD_PROGRAM = (
    "import email;"
    "from mail_mcp.parsers.email_parser import EmailParser;"
    "raw = open(__import__('sys').argv[1], encoding='utf-8').read();"
    "print(EmailParser().parse(email.message_from_string(raw)).message_id)"
)


def _parse_id(raw: str) -> str:
    return EmailParser().parse(email.message_from_string(raw)).message_id


class TestGeneratedMessageId:
    """Tests for the placeholder id of mail without a Message-ID header."""

    def test_generated_id_is_used_when_header_is_missing(self):
        assert _parse_id(RAW_WITHOUT_MESSAGE_ID).startswith("<no-message-id-")

    def test_real_message_id_is_preferred(self):
        raw = RAW_WITHOUT_MESSAGE_ID.replace(
            "From:", "Message-ID: <real@maven.apache.org>\nFrom:", 1
        )
        assert _parse_id(raw) == "<real@maven.apache.org>"

    def test_generated_id_is_stable_within_a_process(self):
        assert _parse_id(RAW_WITHOUT_MESSAGE_ID) == _parse_id(RAW_WITHOUT_MESSAGE_ID)

    def test_different_messages_get_different_ids(self):
        other = RAW_WITHOUT_MESSAGE_ID.replace("Body text.", "Different body.")
        assert _parse_id(RAW_WITHOUT_MESSAGE_ID) != _parse_id(other)

    def test_generated_id_is_stable_across_processes(self, tmp_path):
        """
        The actual regression: the id must not depend on the hash seed.

        The id doubles as the Elasticsearch document id, so a per-process value
        made every indexing run insert a fresh copy of the same message instead
        of updating it. Python randomizes str hashing per process, which is why
        this is checked in child processes with opposing seeds rather than here.
        """
        raw_file = tmp_path / "message.eml"
        raw_file.write_text(RAW_WITHOUT_MESSAGE_ID, encoding="utf-8")

        src_root = str(pathlib.Path(mail_mcp.__file__).resolve().parent.parent)
        ids = []
        for seed in ("0", "1", "12345"):
            env = dict(os.environ, PYTHONHASHSEED=seed)
            env["PYTHONPATH"] = src_root + os.pathsep + env.get("PYTHONPATH", "")
            result = subprocess.run(  # noqa: S603
                [sys.executable, "-c", CHILD_PROGRAM, str(raw_file)],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            # structlog writes to stdout too, so the id is the last line.
            ids.append(result.stdout.strip().splitlines()[-1].strip())

        assert len(set(ids)) == 1, f"id differs per process: {ids}"
        assert ids[0].startswith("<no-message-id-")
