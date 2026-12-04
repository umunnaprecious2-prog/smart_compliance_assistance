-- Regulation library: source tracking and versioning.
-- Existing rows become user uploads (sourceType 'user', version 1, current).

-- AlterTable
ALTER TABLE "Document" ADD COLUMN     "contentHash" TEXT,
ADD COLUMN     "effectiveAt" TIMESTAMP(3),
ADD COLUMN     "externalId" TEXT,
ADD COLUMN     "isCurrent" BOOLEAN NOT NULL DEFAULT true,
ADD COLUMN     "jurisdiction" TEXT,
ADD COLUMN     "language" TEXT,
ADD COLUMN     "publishedAt" TIMESTAMP(3),
ADD COLUMN     "regulator" TEXT,
ADD COLUMN     "source" TEXT,
ADD COLUMN     "sourceType" TEXT NOT NULL DEFAULT 'user',
ADD COLUMN     "sourceUrl" TEXT,
ADD COLUMN     "supersededAt" TIMESTAMP(3),
ADD COLUMN     "title" TEXT,
ADD COLUMN     "version" INTEGER NOT NULL DEFAULT 1;

-- CreateIndex
CREATE INDEX "Document_sourceType_isCurrent_idx" ON "Document"("sourceType", "isCurrent");

-- CreateIndex
CREATE INDEX "Document_jurisdiction_idx" ON "Document"("jurisdiction");

-- CreateIndex
CREATE UNIQUE INDEX "Document_source_externalId_version_key" ON "Document"("source", "externalId", "version");
