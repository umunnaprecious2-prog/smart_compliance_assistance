import { Prisma } from '@prisma/client';
import { prisma } from '../lib/prisma.ts';
import { generateEmbedding } from '../utils/ai.helper.ts';

const STOP_WORDS = new Set(['a', 'an', 'and', 'are', 'as', 'at', 'be', 'but', 'by', 'for', 'if', 'in', 'into', 'is', 'it', 'no', 'not', 'of', 'on', 'or', 'such', 'that', 'the', 'their', 'then', 'there', 'these', 'they', 'this', 'to', 'was', 'will', 'with', 'what', 'how', 'where', 'when', 'who', 'tell', 'me', 'about', 'can', 'you']);

export interface SearchFilters {
  // Limit to one document. An explicit documentId may point at an older version.
  documentId?: number;
  // Limit to one jurisdiction code, e.g. "US".
  jurisdiction?: string;
}

const documentFields = { title: true, filename: true, sourceUrl: true, jurisdiction: true, sourceType: true } as const;

const keywordSearch = async (query: string, limit: number, filters: SearchFilters) => {
  const keywords = query
    .toLowerCase()
    .split(/\W+/)
    .filter(w => w.length > 2 && !STOP_WORDS.has(w));

  if (keywords.length === 0) {
    return [];
  }

  const rows = await prisma.documentChunk.findMany({
    select: { id: true, content: true, metadata: true, documentId: true, document: { select: documentFields } },
    where: filters.documentId
      ? { documentId: filters.documentId }
      : { document: { isCurrent: true, ...(filters.jurisdiction ? { jurisdiction: filters.jurisdiction } : {}) } },
    take: limit * 10,
  });
  const chunks = rows.map(({ document, ...chunk }) => ({ ...chunk, ...document }));

  const scored = chunks.map(chunk => {
    const content = chunk.content.toLowerCase();
    let score = 0;

    keywords.forEach(keyword => {
      const regex = new RegExp(`\\b${keyword}\\b`, 'gi');
      const matches = content.match(regex);
      score += (matches ? matches.length : 0);
    });

    return {
      ...chunk,
      distance: 1 - (Math.min(score / (score + 5), 1) * 0.5),
      relevanceScore: score
    };
  });

  return scored
    .sort((a, b) => b.relevanceScore - a.relevanceScore)
    .filter(r => r.relevanceScore > 0)
    .slice(0, limit);
};

/**
 * Finds the chunks closest in meaning to the query.
 * Without a documentId, only current versions are searched (superseded regulation
 * versions are kept for history but never answer questions).
 */
export const semanticSearch = async (query: string, limit = 5, filters: SearchFilters = {}) => {
  if (!process.env.OPENAI_API_KEY) {
    throw new Error("API key required for search. Please configure OPENAI_API_KEY.");
  }

  try {
    const queryVector = await generateEmbedding(query);
    const vectorString = `[${queryVector.join(',')}]`;

    const scope = filters.documentId
      ? Prisma.sql`AND c."documentId" = ${filters.documentId}`
      : Prisma.sql`AND d."isCurrent" = true`;
    const jurisdiction = filters.jurisdiction && !filters.documentId
      ? Prisma.sql`AND d.jurisdiction = ${filters.jurisdiction}`
      : Prisma.empty;

    const results: any[] = await prisma.$queryRaw`
      SELECT c.id, c.content, c.metadata, c."documentId",
             d.title, d.filename, d."sourceUrl", d.jurisdiction, d."sourceType",
             (c.embedding <=> ${vectorString}::vector) AS distance
      FROM "DocumentChunk" c
      JOIN "Document" d ON d.id = c."documentId"
      WHERE c.embedding IS NOT NULL ${scope} ${jurisdiction}
      ORDER BY distance ASC
      LIMIT ${limit};
    `;

    return results;
  } catch (error) {
    console.warn("Vector search failed, falling back to keyword search:", (error as any).message);
    return keywordSearch(query, limit, filters);
  }
};

async function generateMissingEmbeddings(documentId?: number) {
  const chunksToEmbed = await prisma.documentChunk.findMany({
    where: documentId ? { embeddingGenerated: false, documentId } : { embeddingGenerated: false },
    select: { id: true, content: true },
  } as any);

  if (chunksToEmbed.length === 0) return;

  for (const chunk of chunksToEmbed) {
    try {
      const embedding = await generateEmbedding(chunk.content);
      const embeddingStr = `[${embedding.join(',')}]`;

      await prisma.$executeRaw`
        UPDATE "DocumentChunk"
        SET embedding = ${embeddingStr}::vector, "embeddingGenerated" = true
        WHERE id = ${chunk.id}
      `;
    } catch (error) {
      console.error(`Failed to embed chunk ${chunk.id}:`, error);
    }
  }
}
