-- Reverses 0013.
DROP TABLE diagnostic_cards;
DROP FUNCTION diagnostic_cards_frozen();
DROP TRIGGER diagnostic_probes_fixture ON diagnostic_probes;
DROP TRIGGER question_options_fixture ON question_options;
DROP FUNCTION fixture_matches_parent();
ALTER TABLE diagnostic_probes DROP CONSTRAINT diagnostic_probes_keyed,
  DROP COLUMN content_version, DROP COLUMN correct_label, DROP COLUMN options, DROP COLUMN fixture;
ALTER TABLE question_options DROP COLUMN fixture;
ALTER TABLE questions DROP CONSTRAINT questions_fixture_prefix, DROP COLUMN fixture;
ALTER TABLE misconceptions DROP CONSTRAINT misconceptions_fixture_prefix, DROP COLUMN fixture;
ALTER TABLE concept_nodes DROP CONSTRAINT concept_nodes_fixture_prefix, DROP COLUMN fixture;
DROP TABLE content_versions;
DROP FUNCTION content_versions_forward_only();
