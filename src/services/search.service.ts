import { prisma } from '../lib/prisma.ts';
import { generateEmbedding } from '../utils/ai.helper.ts';

const STOP_WORDS = new Set(['a', 'an', 'and', 'are', 'as', 'at', 'be', 'but', 'by', 'for', 'if', 'in', 'into', 'is', 'it', 'no', 'not', 'of', 'on', 'or', 'such', 'that', 'the', 'their', 'then', 'there', 'these', 'they', 'this', 'to', 'was', 'will', 'with', 'what', 'how', 'where', 'when', 'who', 'tell', 'me', 'about', 'can', 'you']);

const keywordSearch = async (query: string, limit = 5, documentId?: number, userId?: number) => {
  const keywords = query
    .toLowerCase()
    .split(/\W+/)
    .filter(w => w.length > 2 && !STOP_WORDS.has(w));

  if (keywords.length === 0) {
    return [];
  }

  const where: any = {};
  if (documentId) {
    where.documentId = documentId;
  }
  if (userId !== undefined) {
    where.document = { userId };
  }

  const chunks = await prisma.documentChunk.findMany({
    select: { id: true, content: true, metadata: true },
    where: Object.keys(where).length > 0 ? where : undefined,
    take: limit * 10,
  });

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

export const semanticSearch = async (query: string, limit = 5, documentId?: number, userId?: number) => {
  if (!process.env.GOOGLE_GENAI_API_KEY && !process.env.GEMINI_API_KEY) {
    throw new Error("API key required for search. Please configure GEMINI_API_KEY or run indexing first.");
  }

  try {
    const queryVector = await generateEmbedding(query);
    const vectorString = `[${queryVector.join(',')}]`;

    let results: any[];
    if (documentId && userId !== undefined) {
      results = await prisma.$queryRaw`
        SELECT dc.id, dc.content, dc.metadata, dc."documentId",
        (dc.embedding <=> ${vectorString}::vector) as distance
        FROM "DocumentChunk" dc
        JOIN "Document" d ON d.id = dc."documentId"
        WHERE dc.embedding IS NOT NULL AND dc."documentId" = ${documentId} AND d."userId" = ${userId}
        ORDER BY distance ASC
        LIMIT ${limit};
      `;
    } else if (documentId) {
      results = await prisma.$queryRaw`
        SELECT id, content, metadata, "documentId",
        (embedding <=> ${vectorString}::vector) as distance
        FROM "DocumentChunk"
        WHERE embedding IS NOT NULL AND "documentId" = ${documentId}
        ORDER BY distance ASC
        LIMIT ${limit};
      `;
    } else if (userId !== undefined) {
      results = await prisma.$queryRaw`
        SELECT dc.id, dc.content, dc.metadata, dc."documentId",
        (dc.embedding <=> ${vectorString}::vector) as distance
        FROM "DocumentChunk" dc
        JOIN "Document" d ON d.id = dc."documentId"
        WHERE dc.embedding IS NOT NULL AND d."userId" = ${userId}
        ORDER BY distance ASC
        LIMIT ${limit};
      `;
    } else {
      results = await prisma.$queryRaw`
        SELECT id, content, metadata, "documentId",
        (embedding <=> ${vectorString}::vector) as distance
        FROM "DocumentChunk"
        WHERE embedding IS NOT NULL
        ORDER BY distance ASC
        LIMIT ${limit};
      `;
    }

    return results;
  } catch (error) {
    console.warn("Vector search failed, falling back to keyword search:", (error as any).message);
    return keywordSearch(query, limit, documentId, userId);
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
