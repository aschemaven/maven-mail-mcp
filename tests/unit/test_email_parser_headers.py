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

"""Tests for RFC 2047 header decoding in the email parser."""

import email

from mail_mcp.parsers.email_parser import EmailParser


class TestDecodeMimeHeader:
    """Tests for EmailParser.decode_mime_header."""

    def test_plain_ascii_is_returned_unchanged(self):
        assert EmailParser.decode_mime_header("Re: [VOTE] Release Maven 4.0.0") == (
            "Re: [VOTE] Release Maven 4.0.0"
        )

    def test_empty_and_none_become_empty_string(self):
        assert EmailParser.decode_mime_header(None) == ""
        assert EmailParser.decode_mime_header("") == ""

    def test_quoted_printable_latin1_subject(self):
        # Taken from a real dev@ message: the ASCII words "VOTE" and "Commit"
        # sit inside the encoded word and were previously unsearchable.
        value = "=?ISO-8859-1?Q?Re:_[VOTE]_Commit_Access_for_Herv=E9_Boutemy?="
        assert EmailParser.decode_mime_header(value) == (
            "Re: [VOTE] Commit Access for Hervé Boutemy"
        )

    def test_base64_utf8_name(self):
        assert EmailParser.decode_mime_header("=?UTF-8?B?VGFtw6FzIENzZXJ2ZW7DoWs=?=") == (
            "Tamás Cservenák"
        )

    def test_multipart_encoded_words_are_joined(self):
        value = "=?UTF-8?Q?Rapha=C3=ABl?= =?UTF-8?Q?_Pi=C3=A9roni?="
        assert EmailParser.decode_mime_header(value) == "Raphaël Piéroni"

    def test_non_python_charset_keeps_ascii_portion(self):
        # An unknown charset must not lose the header; errors are replaced.
        value = "=?x-unknown-charset?Q?Maven_4?="
        assert "Maven" in EmailParser.decode_mime_header(value)

    def test_malformed_encoded_word_is_kept_as_is(self):
        value = "=?broken"
        assert EmailParser.decode_mime_header(value) == "=?broken"


class TestParsedMessageHeaders:
    """Tests that parsing a message applies the decoding."""

    def test_subject_and_sender_name_are_decoded(self):
        raw = (
            "From: =?UTF-8?Q?Herv=C3=A9_Boutemy?= <hboutemy@apache.org>\n"
            "Subject: =?ISO-8859-1?Q?Re:_[VOTE]_Herv=E9?=\n"
            "Date: Tue, 15 Oct 2024 10:00:00 +0000\n"
            "Message-ID: <decode-test@maven.apache.org>\n"
            "\n"
            "Body text.\n"
        )
        parsed = EmailParser().parse(email.message_from_string(raw))

        assert parsed.subject == "Re: [VOTE] Hervé"
        assert parsed.from_name == "Hervé Boutemy"
        assert parsed.from_address == "hboutemy@apache.org"

    def test_plain_headers_are_unaffected(self):
        raw = (
            "From: Release Manager <release-manager@apache.org>\n"
            "Subject: [VOTE] Release Maven 4.0.0\n"
            "Date: Tue, 15 Oct 2024 10:00:00 +0000\n"
            "Message-ID: <plain-test@maven.apache.org>\n"
            "\n"
            "Body text.\n"
        )
        parsed = EmailParser().parse(email.message_from_string(raw))

        assert parsed.subject == "[VOTE] Release Maven 4.0.0"
        assert parsed.from_name == "Release Manager"

    def test_missing_subject_falls_back_to_placeholder(self):
        raw = (
            "From: Someone <someone@apache.org>\n"
            "Date: Tue, 15 Oct 2024 10:00:00 +0000\n"
            "Message-ID: <no-subject@maven.apache.org>\n"
            "\n"
            "Body text.\n"
        )
        parsed = EmailParser().parse(email.message_from_string(raw))

        assert parsed.subject == "(No subject)"
