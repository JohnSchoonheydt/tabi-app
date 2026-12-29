"""No private network details in the repo: python3 -m unittest discover -s server

How an instance is hosted (its machines, their addresses, where its secrets live) is kept outside this repo, so the
code could be published. This catches the common slips: a private or tailnet address, a home directory.
"""
import ipaddress
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])(/\d+)?")
OTHER = re.compile(r"fd7a:115c:a1e0:|/home/[a-z]|/Users/[a-z]", re.I)    # a tailnet IPv6 prefix, home directories


def tracked():
    out = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=True).stdout
    for path in out.splitlines():
        name = os.path.basename(path)
        if name.startswith("test_") or not os.path.isfile(os.path.join(ROOT, path)):
            continue                     # tests use made-up private addresses on purpose
        with open(os.path.join(ROOT, path), "rb") as f:
            data = f.read()
        if b"\0" not in data[:4096]:
            yield path, data.decode("utf-8", "replace")


class NothingPrivate(unittest.TestCase):
    def test_no_private_addresses_or_home_directories(self):
        found = []
        for path, text in tracked():
            for n, line in enumerate(text.splitlines(), 1):
                for ip, cidr in IPV4.findall(line):
                    try:
                        addr = ipaddress.ip_address(ip)
                    except ValueError:
                        continue
                    if not cidr and any(addr in net for net in PRIVATE):     # a range like 10.0.0.0/8 is fine
                        found.append("%s:%d: %s" % (path, n, ip))
                if OTHER.search(line):
                    found.append("%s:%d: %s" % (path, n, line.strip()[:80]))
        self.assertEqual(found, [], "keep these in the deployment's own config, not in this repo")


if __name__ == "__main__":
    unittest.main()
