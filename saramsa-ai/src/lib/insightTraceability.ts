/**
 * Links analysis insights (free text) to work items, for the "Insight:" badge on a user story.
 *
 * A link needs a real match, not shared filler words:
 * - when the item has a feature (`featureArea`), every significant term of the feature name must
 *   appear in the insight (normalised, whole words, plurals folded); a story about "Board View"
 *   never links to an insight that only names the "Reporting Dashboard";
 * - when it has none, at least {@link MIN_KEY_TERMS} key terms of its title / tags must appear;
 * - positive-highlight insights (praise) never link to bug items;
 * - stopwords and generic product words ("feature", "user", "the", ...) never count.
 * Nothing matching means no link (no badge).
 */

export interface TraceableWorkItem {
  id: string;
  title: string;
  description?: string;
  tags?: string[];
  featureArea?: string;
  /** The work item type (`bug`, `story`, ...); bugs never link to positive insights. */
  type?: string;
}

export interface TraceMatch<T> {
  item: T;
  score: number;
  matched: string[];
}

const MIN_TOKEN_LEN = 3;
/** Key terms (title / tags) an item without a feature must share with the insight. */
const MIN_KEY_TERMS = 2;
/** Score of a feature-name match; key terms shared on top of it add one each. */
const FEATURE_MATCH_SCORE = 2;

const STOPWORDS = new Set([
  // function words
  'the', 'and', 'for', 'with', 'that', 'this', 'these', 'those', 'are', 'was', 'were', 'is', 'from',
  'into', 'onto', 'about', 'over', 'under', 'has', 'have', 'had', 'been', 'being', 'can', 'cannot',
  'not', 'but', 'their', 'they', 'them', 'its', 'our', 'your', 'you', 'when', 'while', 'which', 'who',
  'what', 'where', 'why', 'how', 'should', 'would', 'could', 'will', 'shall', 'may', 'might', 'must',
  'than', 'then', 'very', 'really', 'also', 'too', 'just', 'only', 'even', 'such', 'some', 'many',
  'more', 'most', 'less', 'least', 'all', 'any', 'each', 'every', 'both', 'other', 'others',
  'several', 'across', 'within', 'without', 'between', 'there', 'here', 'out', 'off', 'per', 'via',
  'yet', 'still', 'often', 'due', 'like', 'get', 'gets', 'got', 'make', 'makes', 'made',
  // generic product / feedback words
  'feature', 'user', 'customer', 'client', 'people', 'app', 'application', 'product', 'platform',
  'tool', 'system', 'issue', 'problem', 'feedback', 'comment', 'request', 'story', 'item',
  'need', 'want', 'use', 'using', 'used', 'add', 'adding', 'improve', 'improved', 'improvement',
  'better', 'new', 'allow', 'enable', 'ability', 'able', 'option', 'way', 'overall', 'general',
  'highlight', 'positive', 'negative', 'neutral', 'sentiment', 'area', 'misc', 'gap',
]);

const POSITIVE_INSIGHT =
  /\b(positive (highlights?|feedback|sentiment|experiences?)|praised?|praising|loved|appreciated|well[\s-]received|strengths?|delight(ed|ful)|favou?rite|bright spots?|(is|are) working well|works well)\b/i;

function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/[_-]+/g, ' ')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Folds simple plurals so "boards" matches "board" (applied to both sides). */
function stem(token: string): string {
  if (token.length > 4 && token.endsWith('ies')) return `${token.slice(0, -3)}y`;
  if (token.length > 3 && token.endsWith('s') && !token.endsWith('ss') && !token.endsWith('us')) return token.slice(0, -1);
  return token;
}

/** Significant, stemmed, de-duplicated terms of a text. */
function terms(text: string | undefined): string[] {
  if (!text) return [];
  const out = new Set<string>();
  for (const raw of normalize(text).split(' ')) {
    if (raw.length < MIN_TOKEN_LEN || /^\d+$/.test(raw)) continue;
    const token = stem(raw);
    if (STOPWORDS.has(raw) || STOPWORDS.has(token)) continue;
    out.add(token);
  }
  return Array.from(out);
}

export function isPositiveInsight(insight: string): boolean {
  return POSITIVE_INSIGHT.test(insight);
}

/** Scores one insight against one item; null when it is not a real match. */
function matchInsight(item: TraceableWorkItem, insight: string): { score: number; matched: string[] } | null {
  if (!insight) return null;
  if ((item.type || '').toLowerCase() === 'bug' && isPositiveInsight(insight)) return null;
  const insightTerms = new Set(terms(insight));
  if (insightTerms.size === 0) return null;

  const featureTerms = terms(item.featureArea);
  const keyTerms = terms([item.title, ...(item.tags || [])].join(' ')).filter((t) => !featureTerms.includes(t));
  const sharedKeys = keyTerms.filter((t) => insightTerms.has(t));

  if (featureTerms.length > 0) {
    if (!featureTerms.every((t) => insightTerms.has(t))) return null;
    return { score: FEATURE_MATCH_SCORE + sharedKeys.length, matched: [...featureTerms, ...sharedKeys] };
  }
  if (sharedKeys.length < MIN_KEY_TERMS) return null;
  return { score: sharedKeys.length, matched: sharedKeys };
}

export function getRelatedWorkItemsForInsight(
  items: TraceableWorkItem[],
  insightText: string,
  limit = 3
): TraceMatch<TraceableWorkItem>[] {
  if (!insightText || !Array.isArray(items) || items.length === 0) return [];
  const matches: TraceMatch<TraceableWorkItem>[] = [];
  for (const item of items) {
    const match = matchInsight(item, insightText);
    if (match) matches.push({ item, ...match });
  }
  return matches.sort((a, b) => b.score - a.score).slice(0, Math.max(0, limit));
}

export function getRelatedInsightsForWorkItem(
  insights: string[],
  workItem: TraceableWorkItem,
  limit = 3
): TraceMatch<string>[] {
  if (!Array.isArray(insights) || insights.length === 0) return [];
  const matches: TraceMatch<string>[] = [];
  for (const insight of insights) {
    const match = matchInsight(workItem, insight);
    if (match) matches.push({ item: insight, ...match });
  }
  return matches.sort((a, b) => b.score - a.score).slice(0, Math.max(0, limit));
}
