import { Router } from 'express';
import { listAlerts, validateIngestionRun, recordIngestionRun, listIngestionRuns } from '../services/monitoring.service.ts';

const pageSize = (value: unknown, fallback: number, max: number) =>
  Math.min(Math.max(parseInt(String(value ?? fallback), 10) || fallback, 1), max);

// ---------- Public: change alerts (mounted under /api/alerts) ----------

export const alertRouter = Router();

/**
 * @swagger
 * /api/alerts:
 *   get:
 *     summary: Recent regulatory changes (new regulations and new versions)
 *     tags:
 *       - Monitoring
 *     parameters:
 *       - in: query
 *         name: jurisdiction
 *         schema: { type: string, example: UK }
 *       - in: query
 *         name: limit
 *         schema: { type: integer, default: 20, maximum: 100 }
 *       - in: query
 *         name: offset
 *         schema: { type: integer, default: 0 }
 *     responses:
 *       200:
 *         description: Alerts, newest first
 */
alertRouter.get('/', async (req, res) => {
  const limit = pageSize(req.query.limit, 20, 100);
  const offset = Math.max(parseInt(String(req.query.offset ?? '0'), 10) || 0, 0);
  const jurisdiction = typeof req.query.jurisdiction === 'string' ? req.query.jurisdiction.toUpperCase() : undefined;

  try {
    res.json({ ...(await listAlerts({ jurisdiction, limit, offset })), limit, offset });
  } catch (error) {
    console.error('[Alerts] List error:', error);
    res.status(500).json({ error: 'Failed to list alerts' });
  }
});

// ---------- Admin: ingestion run log (mounted under /api/admin/ingestion-runs) ----------

export const ingestionRunRouter = Router();

/**
 * @swagger
 * /api/admin/ingestion-runs:
 *   post:
 *     summary: Record the result of one pipeline run (used by the pipeline)
 *     tags:
 *       - Monitoring
 *     security:
 *       - AdminKey: []
 *     responses:
 *       201:
 *         description: Recorded
 *       400:
 *         description: Invalid input
 *       401:
 *         description: Missing or invalid admin key (x-admin-key header)
 *       503:
 *         description: Admin routes are switched off (ADMIN_API_KEY not set)
 *   get:
 *     summary: Recent pipeline runs
 *     tags:
 *       - Monitoring
 *     security:
 *       - AdminKey: []
 *     parameters:
 *       - in: query
 *         name: source
 *         schema: { type: string }
 *       - in: query
 *         name: limit
 *         schema: { type: integer, default: 20, maximum: 200 }
 *     responses:
 *       200:
 *         description: Runs, newest first
 *       401:
 *         description: Missing or invalid admin key (x-admin-key header)
 *       503:
 *         description: Admin routes are switched off (ADMIN_API_KEY not set)
 */
ingestionRunRouter.post('/', async (req, res) => {
  const { value, errors } = validateIngestionRun(req.body);
  if (!value) {
    return res.status(400).json({ error: 'Invalid ingestion run', details: errors });
  }
  try {
    const run = await recordIngestionRun(value);
    res.status(201).json({ id: run.id });
  } catch (error) {
    console.error('[Ingestion runs] Record error:', error);
    res.status(500).json({ error: 'Failed to record ingestion run' });
  }
});

ingestionRunRouter.get('/', async (req, res) => {
  const limit = pageSize(req.query.limit, 20, 200);
  const source = typeof req.query.source === 'string' ? req.query.source : undefined;
  try {
    res.json({ runs: await listIngestionRuns({ source, limit }) });
  } catch (error) {
    console.error('[Ingestion runs] List error:', error);
    res.status(500).json({ error: 'Failed to list ingestion runs' });
  }
});
