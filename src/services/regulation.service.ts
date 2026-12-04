import { createHash } from 'crypto';
import { prisma } from '../lib/prisma.ts';
import { semanticChunk } from '../utils/chunking.helper.ts';
import { generateEmbeddings } from '../utils/ai.helper.ts';

// A regulation as sent by the ingestion pipeline (ml/ingestion), already normalized.
export interface RegulationInput {
  source: string;          // adapter name, e.g. "us_federal_register"
  externalId: string;      // the source's own id, e.g. "2026-23429"
  title: string;
  text: string;
  jurisdiction: string;    // e.g. "US", "UK", "EU", "NG", "US-CA"
  regulator?: string;
  sourceUrl: string;
  language?: string;
  publishedAt?: Date;
  effectiveAt?: Date;
}

export interface IngestResult {
  status: 'new' | 'updated' | 'unchanged';
  documentId: number;
  version: number;
  chunkCount?: number;
}

export const MAX_REGULATION_CHARS = 5_000_000;

// Raised when the embedding API fails; nothing has been written to the database at that point.
export class EmbeddingError extends Error {}

const SOURCE_PATTERN = /^[a-z0-9_]{2,64}$/;
const JURISDICTION_PATTERN = /^[A-Z]{2,3}(-[A-Z0-9]{1,10})?$/;
const LANGUAGE_PATTERN = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/;

const requiredString = (body: any, field: string, errors: string[], max = 1000): string => {
  const value = body?.[field];
  if (typeof value !== 'string' || value.trim() === '') {
    errors.push(`${field} is required`);
    return '';
  }
  if (value.length > max) errors.push(`${field} must be at most ${max} characters`);
  return value.trim();
};

const optionalDate = (body: any, field: string, errors: string[]): Date | undefined => {
  const value = body?.[field];
  if (value === undefined || value === null || value === '') return undefined;
  const date = new Date(value);
  if (typeof value !== 'string' || Number.isNaN(date.getTime())) {
    errors.push(`${field} must be an ISO date such as 2026-12-04`);
    return undefined;
  }
  return date;
};

// Checks the request body and returns either a clean RegulationInput or a list of problems.
export const validateRegulationInput = (body: any): { value?: RegulationInput; errors: string[] } => {
  const errors: string[] = [];

  const source = requiredString(body, 'source', errors, 64);
  const externalId = requiredString(body, 'externalId', errors, 200);
  const title = requiredString(body, 'title', errors, 2000);
  const text = requiredString(body, 'text', errors, MAX_REGULATION_CHARS);
  const jurisdiction = requiredString(body, 'jurisdiction', errors, 20);
  const sourceUrl = requiredString(body, 'sourceUrl', errors, 2000);

  if (source && !SOURCE_PATTERN.test(source)) errors.push('source must be lowercase letters, digits and underscores');
  if (jurisdiction && !JURISDICTION_PATTERN.test(jurisdiction)) errors.push('jurisdiction must be a code such as US, UK, EU, NG or US-CA');
  if (sourceUrl) {
    try {
      const url = new URL(sourceUrl);
      if (url.protocol !== 'https:' && url.protocol !== 'http:') errors.push('sourceUrl must be an http(s) URL');
    } catch {
      errors.push('sourceUrl must be a valid URL');
    }
  }

  const regulator = body?.regulator;
  if (regulator !== undefined && (typeof regulator !== 'string' || regulator.length > 500)) {
    errors.push('regulator must be a string of at most 500 characters');
  }

  const language = body?.language ?? 'en';
  if (typeof language !== 'string' || !LANGUAGE_PATTERN.test(language)) {
    errors.push('language must be a language code such as en or fr');
  }

  const publishedAt = optionalDate(body, 'publishedAt', errors);
  const effectiveAt = optionalDate(body, 'effectiveAt', errors);

  if (errors.length > 0) return { errors };

  return {
    errors,
    value: {
      source, externalId, title, text, jurisdiction, sourceUrl,
      regulator: regulator?.trim() || undefined,
      language, publishedAt, effectiveAt,
    },
  };
};

// PostgreSQL cannot store null characters in text, and other control characters are noise.
// Tabs and newlines are kept.
const CONTROL_CHARACTERS = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g;

// Whitespace differences alone should not count as a new version.
const normalizeText = (text: string) => text
  .replace(CONTROL_CHARACTERS, '')
  .replace(/\r\n?/g, '\n')
  .replace(/[ \t]+/g, ' ')
  .replace(/\n{3,}/g, '\n\n')
  .trim();

const sha256 = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex');

/**
 * Stores a regulation as a new document or a new version of an existing one.
 * - Same text as the current version → "unchanged", nothing is written.
 * - Otherwise every chunk is embedded first, then one transaction marks the old
 *   version superseded and inserts the new version with its chunks. If embedding
 *   fails, nothing is stored and the pipeline can retry on its next run.
 */
export const ingestRegulation = async (input: RegulationInput): Promise<IngestResult> => {
  const text = normalizeText(input.text);
  const contentHash = sha256(text);
  const key = { source: input.source, externalId: input.externalId };

  const current = await prisma.document.findFirst({
    where: { ...key, isCurrent: true },
    select: { id: true, version: true, contentHash: true },
  });

  if (current && current.contentHash === contentHash) {
    return { status: 'unchanged', documentId: current.id, version: current.version };
  }

  const latest = await prisma.document.findFirst({
    where: key,
    orderBy: { version: 'desc' },
    select: { version: true },
  });
  const version = (latest?.version ?? 0) + 1;

  const chunks = semanticChunk(text);
  let vectors: number[][];
  try {
    vectors = await generateEmbeddings(chunks);
  } catch (error: any) {
    throw new EmbeddingError(error?.message ?? 'Embedding failed');
  }

  const created = await prisma.$transaction(async (tx) => {
    if (current) {
      await tx.document.update({
        where: { id: current.id },
        data: { isCurrent: false, supersededAt: new Date() },
      });
    }

    const document = await tx.document.create({
      data: {
        filename: input.title.slice(0, 255),
        content: text,
        embedding: '',
        sourceType: 'regulation',
        source: input.source,
        externalId: input.externalId,
        title: input.title,
        jurisdiction: input.jurisdiction,
        regulator: input.regulator,
        sourceUrl: input.sourceUrl,
        language: input.language,
        publishedAt: input.publishedAt,
        effectiveAt: input.effectiveAt,
        contentHash,
        version,
        isCurrent: true,
      },
    });

    for (let i = 0; i < chunks.length; i++) {
      const metadata = JSON.stringify({
        source: input.source,
        externalId: input.externalId,
        version,
        chunkIndex: i,
        sourceUrl: input.sourceUrl,
      });
      const vector = `[${vectors[i].join(',')}]`;
      await tx.$executeRaw`
        INSERT INTO "DocumentChunk" (content, metadata, embedding, "embeddingGenerated", "documentId")
        VALUES (${chunks[i]}, ${metadata}::jsonb, ${vector}::vector, true, ${document.id})
      `;
    }

    // Same transaction: an alert exists exactly when its version was stored.
    await tx.regulationAlert.create({
      data: {
        changeType: current ? 'updated' : 'new',
        title: input.title,
        jurisdiction: input.jurisdiction,
        regulator: input.regulator,
        source: input.source,
        sourceUrl: input.sourceUrl,
        version,
        documentId: document.id,
      },
    });

    return document;
  }, { timeout: 300_000, maxWait: 10_000 });

  return {
    status: current ? 'updated' : 'new',
    documentId: created.id,
    version,
    chunkCount: chunks.length,
  };
};

const regulationSummary = {
  id: true, title: true, source: true, externalId: true, jurisdiction: true, regulator: true,
  sourceUrl: true, language: true, publishedAt: true, effectiveAt: true, version: true,
  isCurrent: true, supersededAt: true, createdAt: true,
} as const;

export const listRegulations = async (filters: { jurisdiction?: string; source?: string; limit: number; offset: number }) => {
  const where = {
    sourceType: 'regulation',
    isCurrent: true,
    ...(filters.jurisdiction ? { jurisdiction: filters.jurisdiction } : {}),
    ...(filters.source ? { source: filters.source } : {}),
  };
  const [total, items] = await Promise.all([
    prisma.document.count({ where }),
    prisma.document.findMany({
      where,
      select: regulationSummary,
      orderBy: [{ publishedAt: 'desc' }, { id: 'desc' }],
      take: filters.limit,
      skip: filters.offset,
    }),
  ]);
  return { total, items };
};

// All versions of the regulation that document `id` belongs to, newest first.
export const getRegulationVersions = async (id: number) => {
  const document = await prisma.document.findFirst({
    where: { id, sourceType: 'regulation' },
    select: { source: true, externalId: true },
  });
  if (!document) return null;

  return prisma.document.findMany({
    where: { source: document.source, externalId: document.externalId },
    select: regulationSummary,
    orderBy: { version: 'desc' },
  });
};
