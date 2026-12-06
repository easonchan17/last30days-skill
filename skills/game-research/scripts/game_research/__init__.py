"""Game player research tool: traceable evidence from approved public sources.

Package layout
--------------
``cli``          command line (``python -m game_research``)
``db``           SQLite schema and connection factory
``repository``   create, read and link records; originals and AI output stay apart
``sources``      platform registry (what may be collected, how) and the clients
``collect``      collection runs that write originals into the store
``evidence``     manual evidence entry and JSON importers
``queries``      research dimensions, languages and search-term checks
``lexicon``      phrase banks per dimension and language
``retention``    re-verification and deletion of disappeared evidence
``report``       the Chinese Markdown report
"""

__version__ = "0.1.0"
