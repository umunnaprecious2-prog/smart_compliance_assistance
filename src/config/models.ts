// Central place for OpenAI model names. Override either with environment variables.
// The embedding model must produce 3072-dimension vectors to match the
// DocumentChunk.embedding column (vector(3072)) in prisma/schema.prisma;
// text-embedding-3-large does by default.
export const MODELS = {
    GENERATIVE: process.env.OPENAI_MODEL || "gpt-4.1-mini",
    EMBEDDING: process.env.OPENAI_EMBEDDING_MODEL || "text-embedding-3-large",
} as const;

export const EMBEDDING_DIMENSIONS = 3072;
