import express from 'express';
import multer from 'multer';
import fs from 'fs/promises';
import { extractTextFromPDF } from '../utils/file.helper.ts';
import { semanticChunkWithMetrics } from '../utils/chunking.helper.ts';
import { processAndSaveChunks } from '../services/documentChunk.service.ts';
import { prisma } from '../lib/prisma.ts';

const router = express.Router();
const upload = multer({ dest: 'uploads/' });

const isPdfFile = async (filePath: string): Promise<boolean> => {
  const handle = await fs.open(filePath, 'r');
  try {
    const header = Buffer.alloc(5);
    await handle.read(header, 0, 5, 0);
    return header.toString('latin1') === '%PDF-';
  } finally {
    await handle.close();
  }
};

/**
 * @swagger
 * /upload:
 *   get:
 *     summary: List all uploaded documents
 *     description: Retrieves a list of all documents that have been uploaded and indexed
 *     tags:
 *       - Upload
 *     security:
 *       - AdminKey: []
 *     responses:
 *       401:
 *         description: Missing or invalid admin key (x-admin-key header)
 *       503:
 *         description: Admin routes are switched off (ADMIN_API_KEY not set)
 *       200:
 *         description: Array of documents
 *         content:
 *           application/json:
 *             schema:
 *               type: array
 *               items:
 *                 $ref: '#/components/schemas/Document'
 *       500:
 *         description: Internal server error
 */
router.get('/', async (req, res) => {
  try {
    // List metadata only: never send every document's full text to the browser.
    const documents = await prisma.document.findMany({
      // Regulations are listed separately at /api/regulations.
      where: { sourceType: 'user' },
      select: { id: true, filename: true, createdAt: true, _count: { select: { chunks: true } } },
      orderBy: { createdAt: 'desc' },
    });
    res.json(documents.map(({ _count, ...doc }) => ({ ...doc, chunkCount: _count.chunks })));
  } catch (error) {
    console.error('List Documents Error:', error);
    res.status(500).json({ error: 'Failed to list documents' });
  }
});

/**
 * @swagger
 * /upload:
 *   post:
 *     summary: Upload and index a PDF document
 *     description: |
 *       Uploads a PDF file, extracts text, chunks the content using semantic chunking,
 *       and creates embeddings for semantic search. Processing includes PII detection and redaction.
 *     tags:
 *       - Upload
 *     requestBody:
 *       required: true
 *       content:
 *         multipart/form-data:
 *           schema:
 *             type: object
 *             required:
 *               - pdf
 *             properties:
 *               pdf:
 *                 type: string
 *                 format: binary
 *                 description: PDF file to upload and process
 *     security:
 *       - AdminKey: []
 *     responses:
 *       401:
 *         description: Missing or invalid admin key (x-admin-key header)
 *       503:
 *         description: Admin routes are switched off (ADMIN_API_KEY not set)
 *       200:
 *         description: Document uploaded and processed successfully
 *         content:
 *           application/json:
 *             schema:
 *               type: object
 *               properties:
 *                 document:
 *                   $ref: '#/components/schemas/Document'
 *                 chunks:
 *                   type: number
 *                   description: Number of chunks created from the document
 *                 chunking_metrics:
 *                   type: object
 *                   properties:
 *                     total_chunks:
 *                       type: number
 *                     avg_chunk_size:
 *                       type: number
 *                     embedding_time_ms:
 *                       type: number
 *       400:
 *         description: No file uploaded or invalid file format
 *         content:
 *           application/json:
 *             schema:
 *               $ref: '#/components/schemas/Error'
 *       500:
 *         description: Internal server error during processing
 *         content:
 *           application/json:
 *             schema:
 *               $ref: '#/components/schemas/Error'
 */
router.post('/', upload.single('pdf'), async (req, res) => {
  if (!req.file) {
    return res.status(400).json({ error: 'No file uploaded' });
  }

  try {
    console.log('File received:', req.file.originalname);

    // Every PDF starts with "%PDF-". Rejecting anything else stops the AI OCR fallback
    // from "extracting" made-up text from non-PDF files.
    if (!(await isPdfFile(req.file.path))) {
      return res.status(400).json({ error: 'Only PDF files are supported' });
    }

    let extraction: Awaited<ReturnType<typeof extractTextFromPDF>>;
    let chunkingMetrics: Awaited<ReturnType<typeof semanticChunkWithMetrics>>;

    try {
      extraction = await extractTextFromPDF(req.file.path);

      chunkingMetrics = semanticChunkWithMetrics(extraction.text);

      console.log(
        `[Upload] Extracted via "${extraction.strategy}" — ${chunkingMetrics.totalChunks} semantic chunks ` +
        `(avg ${chunkingMetrics.avgChunkSize}B, ratio ${chunkingMetrics.compressionRatio})` +
        (extraction.pageCount ? `, ${extraction.pageCount} pages` : '')
      );
    } catch (extractionError) {
      console.error('Extraction Error:', extractionError);
      return res.status(422).json({
        error: 'Failed to extract text from PDF',
        detail: (extractionError as any).message,
      });
    }

    try {
      const savedDoc = await processAndSaveChunks(chunkingMetrics.chunks, req.file.originalname);
      console.log(`[Database] ${savedDoc.chunks.length} semantic chunks saved to PostgreSQL.`);

      res.status(200).json({
        message: 'File processed and saved successfully',
        documentId: savedDoc.id,
        chunksCount: chunkingMetrics.totalChunks,
        pageCount: extraction.pageCount ?? null,
        extractionStrategy: extraction.strategy,
        chunkingStrategy: 'semantic-paragraph-aware',
        avgChunkSize: chunkingMetrics.avgChunkSize,
      });
    } catch (dbError) {
      console.error('Database Persistence Error:', dbError);
      return res.status(500).json({ error: 'Failed to save chunks to the database' });
    }

  } finally {
    if (req.file?.path) {
      await fs.unlink(req.file.path).catch(e => console.error('Cleanup Error:', e));
    }
  }
});

export default router;
