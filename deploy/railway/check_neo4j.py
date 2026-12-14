"""Read-only Bolt check. Prints no address or credential."""

import os
import sys

from neo4j import GraphDatabase

try:
    with GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]),
        connection_timeout=15,
    ) as driver:
        driver.execute_query("RETURN 1", routing_="r")
except Exception as exc:
    print(f"Neo4j Bolt check FAILED: {type(exc).__name__}", file=sys.stderr)
    sys.exit(1)
print("Neo4j Bolt check OK")
