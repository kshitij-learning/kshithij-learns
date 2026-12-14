-- 0028 (v0.48): two more decision kinds, so explain can start from a card and reach every
-- record it is built from. `card_compile`: compile logs one per card, naming the records the
-- card rests on. `bakeoff_promote`: promote names the bake-off arm a concept's misconceptions
-- came from, where that arm's model calls are charged. Nothing else changes.
ALTER TABLE decision_log DROP CONSTRAINT decision_log_kind_check;
ALTER TABLE decision_log ADD CONSTRAINT decision_log_kind_check CHECK (kind IN (
  'concept_mapping', 'misconception_match', 'validator_reject', 'gate_block', 'model_route',
  'budget_stop', 'review', 'tutor_step', 'gap_update', 'card_compile', 'bakeoff_promote'));
