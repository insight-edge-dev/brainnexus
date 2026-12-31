"""Company intelligence (Mission 48; PROPOSED ADR-0089, beyond RC4; pre-T00): what is publicly known about a company, over years.

``rules``     pure functions: parts of time, addresses, dates and how sure they are, fingerprints.
``profiles``  what a company wants to know and from which day on; every change is a version.
``sources``   addresses that were found; a second person approves each before it is read.
``jobs``      a history in parts: start, pause, go on, cancel, budgets, what is due.
``reader``    the research worker: robots, one page after the other, dates, versions.
``facts``     statements with their exact words; a second person approves; approved ones go into the one searchable store.
``questions`` answers from approved facts only, each with its source; no answer without evidence.
``overview``  what was read and what was not, timelines, competitors, gaps, contradictions.
``keeping``   export, retention and deletion.
"""
