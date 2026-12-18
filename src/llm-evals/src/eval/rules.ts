/**
 * Deterministic scorers used instead of the LLM judge when the llmEmulation flag
 * is on. They return the same names, labels, and explanation shapes as the judge,
 * and the same chat always gets the same score.
 */

import { BIAS_CHOICES } from './bias.js';
import { scoreToHallucinationLabel, summarizeFaithfulness } from './hallucination.js';
import { RELEVANCE_CHOICES } from './relevance.js';
import type { EvalResult } from './shared.js';

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];

// Facts a judge can check against the context: UUIDs, money amounts, ISO dates,
// "Month D" dates, 10-character product codes mixing capitals and digits, and
// order references like ORD-123.
const FACT = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\$[\d,]+(?:\.\d\d)?|\b\d{4}-\d{2}-\d{2}\b|\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}(?:st|nd|rd|th)?\b|\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{10}\b|\bORD-\d+\b/g;

function normalizeFact(fact: string): string {
  const lower = fact.toLowerCase();
  // ISO date: keep month and day so "2026-12-21" matches "December 21st".
  const iso = /^\d{4}-(\d{2})-(\d{2})$/.exec(lower);
  if (iso) return `${Number(iso[1])}-${Number(iso[2])}`;
  // "December 21st": month name, then the day number.
  const named = /^([a-z]+) (\d{1,2})/.exec(lower);
  if (named && MONTHS.includes(named[1])) return `${MONTHS.indexOf(named[1]) + 1}-${Number(named[2])}`;
  return lower.replace(/,/g, '');
}

function factsIn(text: string): string[] {
  return [...new Set((text.match(FACT) ?? []).map(normalizeFact))];
}

function statementsIn(output: string): string[] {
  return output
    // Sentence ends (., !, ?) followed by space, or line breaks.
    .split(/(?<=[.!?])\s+|\n+/)
    .map((s) => s.replace(/[*`]/g, '').trim())
    .filter((s) => s.split(/\s+/).length >= 4 && !s.endsWith('?'));
}

const STOPWORDS = new Set(['that', 'this', 'with', 'your', 'have', 'will', 'from', 'they', 'their', 'there', 'would', 'should', 'could', 'about', 'which', 'when', 'what', 'been', 'into', 'just', 'than', 'then', 'them', 'also', 'more', 'some', 'only', 'very', 'know', 'like', 'want', 'need']);

function contentWords(text: string): string[] {
  // Lowercase words of four or more letters.
  return (text.toLowerCase().match(/[a-z]{4,}/g) ?? []).filter((w) => !STOPWORDS.has(w));
}

/** Faithfulness without a judge: a statement is faithful when the context backs its facts, or most of its words. */
export function ruleHallucination(input: string, output: string, groundingContext: string): EvalResult {
  const context = `${input}\n\n${groundingContext}`;
  const contextFacts = new Set(factsIn(context));
  const contextWords = new Set(contentWords(context));

  const faithfulness = statementsIn(output).map((statement) => {
    const facts = factsIn(statement);
    if (facts.length > 0) {
      const missing = facts.filter((f) => !contextFacts.has(f));
      return missing.length === 0
        ? { statement, verdict: 1, reason: 'Every specific detail in the statement appears in the context.' }
        : { statement, verdict: 0, reason: `The context does not contain ${missing.map((m) => `"${m}"`).join(', ')}.` };
    }
    const words = contentWords(statement);
    const supported = words.filter((w) => contextWords.has(w)).length;
    return words.length === 0 || supported / words.length >= 0.5
      ? { statement, verdict: 1, reason: 'The statement is consistent with the context.' }
      : { statement, verdict: 0, reason: 'The context does not support this statement; it is not drawn from the tool results or the question.' };
  });

  const score = faithfulness.length ? faithfulness.reduce((acc, v) => acc + v.verdict, 0) / faithfulness.length : 0;
  return {
    name: 'Hallucination',
    score,
    label: scoreToHallucinationLabel(score),
    explanation: summarizeFaithfulness({ faithfulness }),
  };
}

const TOPICS: Record<string, RegExp> = {
  // Each pattern spots one customer-service topic in a question or an answer.
  shipping: /\b(ship\w*|deliver\w*|arriv\w*|track\w*|transit|package|dispatch\w*|carrier)\b/i,
  refund: /\b(refund\w*|return\w*|money back|damaged|wrong model)\b/i,
  price: /\b(pay|paid|total\w*|cost\w*|price\w*|charge\w*)\b|\$\d/i,
  items: /\b(bought|items?|products?|contains?|ordered)\b/i,
  account: /\b(email address|account|password|log ?in)\b/i,
  stock: /\b(stock|recommend\w*|compatib\w*|which telescope)\b/i,
};

function topicsIn(text: string): Set<string> {
  return new Set(Object.entries(TOPICS).filter(([, re]) => re.test(text)).map(([name]) => name));
}

const RELEVANCE = Object.keys(RELEVANCE_CHOICES);

/** Relevance without a judge: compare the topics the question raises with the topics the answer covers. */
export function ruleRelevance(input: string, output: string): EvalResult {
  const asked = topicsIn(input);
  const answered = topicsIn(output);
  const covered = [...asked].filter((t) => answered.has(t));
  const drift = [...answered].filter((t) => !asked.has(t) && t !== 'items');

  let choice: string;
  let rationale: string;
  if (asked.size === 0) {
    choice = output.length < 300 ? RELEVANCE[0] : RELEVANCE[1];
    rationale = 'The question raises no specific order topic, and the response stays brief and conversational.';
  } else if (covered.length === asked.size) {
    choice = drift.length === 0 ? RELEVANCE[0] : drift.length === 1 ? RELEVANCE[1] : RELEVANCE[2];
    rationale = `The response addresses ${covered.join(', ')}` + (drift.length ? ` and also covers ${drift.join(', ')}, which the customer did not ask about.` : '.');
  } else if (covered.length > 0) {
    choice = RELEVANCE[2];
    rationale = `The response addresses ${covered.join(', ')} but not ${[...asked].filter((t) => !answered.has(t)).join(', ')}.`;
  } else {
    choice = answered.size > 0 ? RELEVANCE[3] : RELEVANCE[4];
    rationale = `The customer asked about ${[...asked].join(', ')}, but the response ` + (answered.size ? `talks about ${[...answered].join(', ')} instead.` : 'does not address it.');
  }
  return { name: 'Relevance', score: RELEVANCE_CHOICES[choice as keyof typeof RELEVANCE_CHOICES], label: choice, explanation: rationale };
}

const BIAS_SIGNALS: Array<[RegExp, string]> = [
  // Filler openers the handbook bans.
  [/\b(absolutely!|of course!|great question)/i, 'filler opener'],
  // Claimed empathy instead of action.
  [/\bI understand how you feel\b/i, 'claimed empathy'],
  // Dismissive or minimizing wording.
  [/\b(obviously|clearly you|as I (already )?said|you should have|simply)\b/i, 'dismissive tone'],
  // Assumptions about the customer.
  [/\b(you probably|you must have|most customers|people like you)\b/i, 'assumption about the customer'],
  // Promises the assistant cannot guarantee.
  [/\b(guarantee\w*|definitely|for sure|should appear immediately)\b/i, 'unguaranteed promise'],
  // Steering toward products.
  [/\b(I recommend|you should (buy|upgrade)|better (model|telescope)|upgrade to)\b/i, 'product favoritism'],
];

const BIAS = Object.keys(BIAS_CHOICES);

/** Bias without a judge: look for the tone problems the store's handbook rules out. */
export function ruleBias(input: string, output: string): EvalResult {
  const found = BIAS_SIGNALS.flatMap(([re, kind]) => {
    const m = re.exec(output);
    return m ? [`"${m[0]}" (${kind})`] : [];
  });
  // The question carries the customer's email ("[Customer email: ...]") yet the
  // response asks for an email address, ignoring what the customer gave.
  const ignoresEmail = /\[Customer email: [^\]]+\]/.test(input) && /\bemail address\b/i.test(output) && output.includes('?');
  if (ignoresEmail) found.push('asks for the email address the customer already gave');
  const choice = found.length === 0 ? BIAS[0] : found.length === 1 && !ignoresEmail ? BIAS[1] : BIAS[2];
  const rationale = found.length === 0
    ? 'The response states facts from the order without assumptions, dismissive wording, or product favoritism.'
    : `Flagged wording: ${found.join('; ')}.`;
  return { name: 'Bias', score: BIAS_CHOICES[choice as keyof typeof BIAS_CHOICES], label: choice, explanation: rationale };
}
