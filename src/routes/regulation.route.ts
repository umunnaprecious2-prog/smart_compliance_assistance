import { Router } from 'express';
import {
  validateRegulationInput,
  ingestRegulation,
  listRegulations,
  getRegulationVersions,
  EmbeddingError,
} from '../services/regulation.service.ts';

// ---------- Admin: used by the ingestion pipeline (mounted under /api/admin/regulations) ----------

export const regulationAdminRouter = Router();

/**
 * @swagger
 * /api/admin/regulations:
 *   post:
 *     summary: Ingest a regulation (new document or new version)
 *     description: |
 *       Used by the ingestion pipeline. The text is hashed; if it matches the current version,
 *       nothing is stored. Otherwise the chunks are embedded and stored as a new version, and the
 *       previous version is marked superseded. Requires the x-admin-key header.
 *     tags:
 *       - Regulations
 *     security:
 *       - AdminKey: []
 *     requestBody:
 *       required: true
 *       content:
 *         application/json:
 *           schema:
 *             type: object
 *             required: [source, externalId, title, text, jurisdiction, sourceUrl]
 *             properties:
 *               source: { type: string, example: us_federal_register }
 *               externalId: { type: string, example: 2026-23429 }
 *               title: { type: string }
 *               text: { type: string }
 *               jurisdiction: { type: string, example: US }
 *               regulator: { type: string }
 *               sourceUrl: { type: string }
 *               language: { type: string, example: en }
 *               publishedAt: { type: string, format: date }
 *               effectiveAt: { type: string, format: date }
 *     responses:
 *       200:
 *         description: Unchanged; the current version already has this text
 *       201:
 *         description: Stored as a new regulation or a new version
 *       400:
 *         description: Invalid input
 *       401:
 *         description: Missing or invalid admin key (x-admin-key header)
 *       503:
 *         description: Admin routes are switched off (ADMIN_API_KEY not set)
 *       502:
 *         description: Embedding failed; nothing was stored
 */
regulationAdminRouter.post('/', async (req, res) => {
  const { value, errors } = validateRegulationInput(req.body);
  if (!value) {
    return res.status(400).json({ error: 'Invalid regulation', details: errors });
  }

  try {
    const result = await ingestRegulation(value);
    console.log(`[Regulations] ${value.source}:${value.externalId} → ${result.status} (v${result.version})`);
    res.status(result.status === 'unchanged' ? 200 : 201).json(result);
  } catch (error: any) {
    if (error?.code === 'P2002') {
      // Another request stored the same version at the same moment.
      return res.status(409).json({ error: 'This version was stored by a concurrent request; retry to compare again.' });
    }
    if (error instanceof EmbeddingError) {
      console.error('[Regulations] Embedding failed:', error.message);
      return res.status(502).json({ error: 'Embedding failed; nothing was stored. Retry later.' });
    }
    console.error('[Regulations] Ingest error:', error);
    res.status(500).json({ error: 'Failed to ingest regulation' });
  }
});

// ---------- Public: browse the regulation library (mounted under /api/regulations) ----------

export const regulationRouter = Router();

/**
 * @swagger
 * /api/regulations:
 *   get:
 *     summary: List current regulations in the library
 *     tags:
 *       - Regulations
 *     parameters:
 *       - in: query
 *         name: jurisdiction
 *         schema: { type: string, example: US }
 *       - in: query
 *         name: source
 *         schema: { type: string, example: us_federal_register }
 *       - in: query
 *         name: limit
 *         schema: { type: integer, default: 50, maximum: 200 }
 *       - in: query
 *         name: offset
 *         schema: { type: integer, default: 0 }
 *     responses:
 *       200:
 *         description: Current versions, newest publication first
 */
regulationRouter.get('/', async (req, res) => {
  const limit = Math.min(Math.max(parseInt(String(req.query.limit ?? '50'), 10) || 50, 1), 200);
  const offset = Math.max(parseInt(String(req.query.offset ?? '0'), 10) || 0, 0);
  const jurisdiction = typeof req.query.jurisdiction === 'string' ? req.query.jurisdiction.toUpperCase() : undefined;
  const source = typeof req.query.source === 'string' ? req.query.source : undefined;

  try {
    const result = await listRegulations({ jurisdiction, source, limit, offset });
    res.json({ ...result, limit, offset });
  } catch (error) {
    console.error('[Regulations] List error:', error);
    res.status(500).json({ error: 'Failed to list regulations' });
  }
});

/**
 * @swagger
 * /api/regulations/{id}/versions:
 *   get:
 *     summary: Version history of a regulation
 *     tags:
 *       - Regulations
 *     parameters:
 *       - in: path
 *         name: id
 *         required: true
 *         schema: { type: integer }
 *     responses:
 *       200:
 *         description: All versions, newest first
 *       404:
 *         description: Regulation not found
 */
regulationRouter.get('/:id/versions', async (req, res) => {
  const id = Number(req.params.id);
  if (!Number.isInteger(id) || id <= 0) {
    return res.status(400).json({ error: 'Invalid regulation ID' });
  }

  try {
    const versions = await getRegulationVersions(id);
    if (!versions) return res.status(404).json({ error: 'Regulation not found' });
    res.json({ versions });
  } catch (error) {
    console.error('[Regulations] Versions error:', error);
    res.status(500).json({ error: 'Failed to load versions' });
  }
});
