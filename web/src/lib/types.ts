import type { components } from "@/lib/api-types";

type S = components["schemas"];
export type Question = S["QuestionOut"];
export type Answer = S["AnswerOut"];
export type Card = NonNullable<Answer["card"]>;
export type MisconceptionCard = S["MisconceptionCard"];
export type SlipCard = S["ExecutionSlipCard"];
export type FallbackCard = S["ConceptFallbackCard"];
export type Probe = S["Probe"];
export type Provenance = S["Provenance"];
export type ProbeAnswer = S["ProbeAnswerOut"];
export type Gap = S["GapOut"];
export type Evidence = S["EvidenceOut"];
export type ChapterTest = S["ChapterTestOut"];
export type Topic = S["TopicOut"];
