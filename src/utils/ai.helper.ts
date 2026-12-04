import { getOpenAI, hasOpenAIKey } from "../lib/openai.ts";
import { MODELS, EMBEDDING_DIMENSIONS } from "../config/models.ts";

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
