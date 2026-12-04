import { Router } from 'express';
import { semanticSearch } from '../services/search.service.ts';
import { containsPII, redactPII } from '../utils/pii-redactor.ts';

const searchRouter = Router();

/**
 * @swagger
 * /api/query:
 *   post:
 *     summary: Perform semantic search on documents
 *     description: Searches all indexed documents using semantic similarity based on the query
 *     tags:
 *       - Search
 *     requestBody:
 *       required: true
 *       content:
 *         application/json:
 *           schema:
 *             type: object
 *             required:
 *               - question
 *             properties:
 *               question:
 *                 type: string
 *                 description: The search query
 *                 example: "compliance requirements"
 *     responses:
 *       200:
 *         description: Search results with similarity scores
 *         content:
 *           application/json:
 *             schema:
 *               type: object
 *               properties:
 *                 query:
 *                   type: string
 *                   description: The original query
 *                 results:
 *                   type: array
 *                   items:
 *                     $ref: '#/components/schemas/SearchResult'
 *                   description: Array of matching chunks ranked by similarity
 *       400:
 *         description: Bad request - missing question parameter
 *         content:
 *           application/json:
 *             schema:
 *               $ref: '#/components/schemas/Error'
 *       500:
 *         description: Internal server error
 *         content:
 *           application/json:
 *             schema:
 *               $ref: '#/components/schemas/Error'
 */
searchRouter.post('/query', async (req, res) => {
    try {
        const { question, jurisdiction } = req.body;

        if (!question) {
            return res.status(400).json({ error: 'Question is required' });
        }
        if (jurisdiction !== undefined && (typeof jurisdiction !== 'string' || !/^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,10})?$/.test(jurisdiction))) {
            return res.status(400).json({ error: 'Invalid jurisdiction code' });
        }

        const matches: any[] = await semanticSearch(question, 5, {
            jurisdiction: jurisdiction ? jurisdiction.toUpperCase() : undefined,
        });

        // Same privacy rule as chat: names and emails never leave the server unredacted.
        const results = await Promise.all(matches.map(async (match) => {
            if (!(await containsPII(match.content))) return match;
            return { ...match, content: (await redactPII(match.content)).redactedText };
        }));

        res.status(200).json({
            query: question,
            results
        });
    } catch (error) {
        console.error('Search Error:', error);
        res.status(500).json({ error: 'Failed to perform semantic search' });
    }
});

export default searchRouter;
