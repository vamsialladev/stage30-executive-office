-- Which system made the entry. An earlier program does not name it and gets the default.
ALTER TABLE ledger_entries
    ADD COLUMN origin text NOT NULL DEFAULT 'modern' CHECK (origin IN ('modern', 'legacy'));
