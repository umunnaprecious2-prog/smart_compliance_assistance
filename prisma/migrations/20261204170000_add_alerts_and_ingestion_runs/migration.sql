-- Phase 6: change alerts and the ingestion run log.
-- CreateTable
CREATE TABLE "RegulationAlert" (
    "id" SERIAL NOT NULL,
    "changeType" TEXT NOT NULL,
    "title" TEXT NOT NULL,
    "jurisdiction" TEXT,
    "regulator" TEXT,
    "source" TEXT,
    "sourceUrl" TEXT,
    "version" INTEGER NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "documentId" INTEGER NOT NULL,

    CONSTRAINT "RegulationAlert_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "IngestionRun" (
    "id" SERIAL NOT NULL,
    "source" TEXT NOT NULL,
    "since" TIMESTAMP(3),
    "startedAt" TIMESTAMP(3) NOT NULL,
    "finishedAt" TIMESTAMP(3) NOT NULL,
    "found" INTEGER NOT NULL,
    "new" INTEGER NOT NULL,
    "updated" INTEGER NOT NULL,
    "unchanged" INTEGER NOT NULL,
    "alreadyDone" INTEGER NOT NULL,
    "skipped" INTEGER NOT NULL,
    "failed" INTEGER NOT NULL,
    "errors" JSONB,
    "skips" JSONB,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "IngestionRun_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "RegulationAlert_createdAt_idx" ON "RegulationAlert"("createdAt");

-- CreateIndex
CREATE INDEX "RegulationAlert_jurisdiction_idx" ON "RegulationAlert"("jurisdiction");

-- CreateIndex
CREATE INDEX "IngestionRun_source_startedAt_idx" ON "IngestionRun"("source", "startedAt");

-- AddForeignKey
ALTER TABLE "RegulationAlert" ADD CONSTRAINT "RegulationAlert_documentId_fkey" FOREIGN KEY ("documentId") REFERENCES "Document"("id") ON DELETE CASCADE ON UPDATE CASCADE;

