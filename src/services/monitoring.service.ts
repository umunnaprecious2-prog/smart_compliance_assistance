import { prisma } from '../lib/prisma.ts';

// ---------- Change alerts ----------

export const listAlerts = async (filters: { jurisdiction?: string; limit: number; offset: number }) => {
  const where = filters.jurisdiction ? { jurisdiction: filters.jurisdiction } : {};
  const [total, items] = await Promise.all([
    prisma.regulationAlert.count({ where }),
    prisma.regulationAlert.findMany({
      where,
      orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
      take: filters.limit,
      skip: filters.offset,
    }),
  ]);
  return { total, items };
};

// ---------- Ingestion run log ----------

const COUNT_FIELDS = ['found', 'new', 'updated', 'unchanged', 'alreadyDone', 'skipped', 'failed'] as const;
const MAX_MESSAGES = 200;
const MAX_MESSAGE_LENGTH = 1000;

export interface IngestionRunInput {
  source: string;
  since?: Date;
  startedAt: Date;
  finishedAt: Date;
  counts: Record<(typeof COUNT_FIELDS)[number], number>;
  errors: string[];
  skips: string[];
}

const messageList = (value: unknown, field: string, errors: string[]): string[] => {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value) || value.some(item => typeof item !== 'string')) {
    errors.push(`${field} must be a list of strings`);
    return [];
  }
  return value.slice(0, MAX_MESSAGES).map(item => item.slice(0, MAX_MESSAGE_LENGTH));
};

const dateField = (value: unknown, field: string, errors: string[], required: boolean): Date | undefined => {
  if (value === undefined || value === null || value === '') {
    if (required) errors.push(`${field} is required`);
    return undefined;
  }
  const date = new Date(String(value));
  if (typeof value !== 'string' || Number.isNaN(date.getTime())) {
    errors.push(`${field} must be an ISO date`);
    return undefined;
  }
  return date;
};

export const validateIngestionRun = (body: any): { value?: IngestionRunInput; errors: string[] } => {
  const errors: string[] = [];

  const source = body?.source;
  if (typeof source !== 'string' || !/^[a-z0-9_]{2,64}$/.test(source)) {
    errors.push('source must be lowercase letters, digits and underscores');
  }

  const counts = {} as IngestionRunInput['counts'];
  for (const field of COUNT_FIELDS) {
    const value = body?.[field];
    if (!Number.isInteger(value) || value < 0) {
      errors.push(`${field} must be a whole number of at least 0`);
    } else {
      counts[field] = value;
    }
  }

  const since = dateField(body?.since, 'since', errors, false);
  const startedAt = dateField(body?.startedAt, 'startedAt', errors, true);
  const finishedAt = dateField(body?.finishedAt, 'finishedAt', errors, true);
  const errorMessages = messageList(body?.errors, 'errors', errors);
  const skipMessages = messageList(body?.skips, 'skips', errors);

  if (errors.length > 0) return { errors };
  return {
    errors,
    value: { source, since, startedAt: startedAt!, finishedAt: finishedAt!, counts, errors: errorMessages, skips: skipMessages },
  };
};

export const recordIngestionRun = (run: IngestionRunInput) =>
  prisma.ingestionRun.create({
    data: {
      source: run.source,
      since: run.since,
      startedAt: run.startedAt,
      finishedAt: run.finishedAt,
      ...run.counts,
      errors: run.errors,
      skips: run.skips,
    },
  });

export const listIngestionRuns = (filters: { source?: string; limit: number }) =>
  prisma.ingestionRun.findMany({
    where: filters.source ? { source: filters.source } : {},
    orderBy: [{ startedAt: 'desc' }, { id: 'desc' }],
    take: filters.limit,
  });
