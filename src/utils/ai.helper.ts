import { getOpenAI, hasOpenAIKey } from "../lib/openai.ts";
import { MODELS, EMBEDDING_DIMENSIONS } from "../config/models.ts";

const EMBEDDING_BATCH_SIZE = 100;

// Embeds many texts with one API call per batch of 100. Throws if any batch fails,
// so callers can store all of a document's chunks or none of them.
export const generateEmbeddings = async (texts: string[]): Promise<number[][]> => {
  if (!hasOpenAIKey()) {
    throw new Error("Embedding generation failed: OPENAI_API_KEY is not configured.");
  }

  const vectors: number[][] = [];
  for (let start = 0; start < texts.length; start += EMBEDDING_BATCH_SIZE) {
    const batch = texts.slice(start, start + EMBEDDING_BATCH_SIZE);
    const response = await getOpenAI().embeddings.create(
      { model: MODELS.EMBEDDING, input: batch },
      { timeout: 60000 }
    );
    // The API returns one result per input, tagged with its position in the batch.
    const ordered = [...response.data].sort((a, b) => a.index - b.index);
    for (const item of ordered) {
      if (item.embedding.length !== EMBEDDING_DIMENSIONS) {
        throw new Error(
          `${MODELS.EMBEDDING} returned ${item.embedding.length} dimensions, but the database expects ${EMBEDDING_DIMENSIONS}.`
        );
      }
      vectors.push(item.embedding);
    }
  }
  return vectors;
};

export const generateEmbedding = async (text: string): Promise<number[]> => {
  if (!hasOpenAIKey()) {
    throw new Error("Embedding generation failed: OPENAI_API_KEY is not configured.");
  }

  try {
    const response = await getOpenAI().embeddings.create(
      { model: MODELS.EMBEDDING, input: text },
      { timeout: 15000 }
    );
    const vector = response.data[0].embedding;

    if (vector.length !== EMBEDDING_DIMENSIONS) {
      throw new Error(
        `${MODELS.EMBEDDING} returned ${vector.length} dimensions, but the database expects ${EMBEDDING_DIMENSIONS}.`
      );
    }

    return vector;
  } catch (error) {
    console.warn("[Embeddings] OpenAI embedding failed:", (error as any).message);
    throw new Error(`Embedding generation failed with ${MODELS.EMBEDDING}: ${(error as any).message}`);
  }
};
