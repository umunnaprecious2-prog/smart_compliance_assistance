-- Earlier migrations run in name order, which applies "update_vector_to_1536"
-- after "update_vector_3072", so a fresh database ends up with vector(1536).
-- Force the column to vector(3072) to match schema.prisma and Gemini embeddings.
-- Existing embeddings are only cleared (and flagged for re-indexing) when the
-- dimension actually changes; databases already at 3072 are left untouched.
DO $$
BEGIN
  IF (
    SELECT atttypmod FROM pg_attribute
    WHERE attrelid = '"DocumentChunk"'::regclass AND attname = 'embedding'
  ) IS DISTINCT FROM 3072 THEN
    UPDATE "DocumentChunk" SET embedding = NULL, "embeddingGenerated" = false;
    ALTER TABLE "DocumentChunk" ALTER COLUMN embedding TYPE vector(3072);
  END IF;
END $$;
