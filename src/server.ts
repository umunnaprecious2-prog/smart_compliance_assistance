import express from 'express';
import cors from 'cors';
import path from 'path';
import 'dotenv/config';
import swaggerJsdoc from 'swagger-jsdoc';
import swaggerUi from 'swagger-ui-express';
import uploadRouter from './routes/upload.route.ts';
import searchRoute from './routes/search.route.ts';
import chatRouter from './routes/chat.route.ts';
import indexRouter from './routes/indexing.route.ts';
import { regulationAdminRouter, regulationRouter } from './routes/regulation.route.ts';
import { requireAdminKey } from './middleware/adminAuth.ts';
import { alertRouter, ingestionRunRouter } from './routes/monitoring.route.ts';


const app = express();
const port = Number(process.env.PORT) || 3000;
app.use(cors());

// Regulations can be several megabytes of text. This route checks the admin key before
// reading the body, so only the pipeline can make the server parse a large request.
app.use('/api/admin/regulations', requireAdminKey, express.json({ limit: '20mb' }), regulationAdminRouter);

app.use(express.json());


// ============ SWAGGER CONFIGURATION ============
const swaggerOptions = {
  definition: {
    openapi: '3.0.0',
    info: {
      title: 'Smart Compliance Assistance API',
      version: '1.0.0',
      description: 'API for AI-powered document search and compliance assistance with PDF processing and semantic search capabilities',
      contact: {
        name: 'API Support',
      },
    },
    servers: [
      {
        url: `http://localhost:${port}`,
        description: 'Development Server',
      },
    ],
    components: {
      securitySchemes: {
        AdminKey: {
          type: 'apiKey',
          in: 'header',
          name: 'x-admin-key',
          description: 'The ADMIN_API_KEY value from .env. Needed for uploading and listing documents, indexing, ingestion and the run log.',
        },
      },
      schemas: {
        Error: {
          type: 'object',
          properties: {
            error: {
              type: 'string',
              description: 'Error message',
            },
          },
        },
        Document: {
          type: 'object',
          properties: {
            id: {
              type: 'number',
              description: 'Document ID',
            },
            filename: {
              type: 'string',
              description: 'Original filename',
            },
            createdAt: {
              type: 'string',
              format: 'date-time',
              description: 'Upload timestamp',
            },
            chunkCount: {
              type: 'number',
              description: 'Number of chunks the document was split into',
            },
          },
        },
        SearchResult: {
          type: 'object',
          properties: {
            id: {
              type: 'number',
            },
            content: {
              type: 'string',
              description: 'Chunk content',
            },
            similarity: {
              type: 'number',
              format: 'float',
              description: 'Similarity score (0-1)',
            },
            documentId: {
              type: 'number',
            },
          },
        },
        ChatMessage: {
          type: 'object',
          properties: {
            id: {
              type: 'number',
            },
            role: {
              type: 'string',
              enum: ['user', 'assistant'],
            },
            content: {
              type: 'string',
            },
            timestamp: {
              type: 'string',
              format: 'date-time',
            },
          },
        },
        Session: {
          type: 'object',
          properties: {
            id: {
              type: 'number',
            },
            createdAt: {
              type: 'string',
              format: 'date-time',
            },
            updatedAt: {
              type: 'string',
              format: 'date-time',
            },
            messages: {
              type: 'array',
              items: {
                $ref: '#/components/schemas/ChatMessage',
              },
            },
          },
        },
      },
    },
  },
  apis: [
    './src/routes/upload.route.ts',
    './src/routes/search.route.ts',
    './src/routes/chat.route.ts',
    './src/routes/indexing.route.ts',
    './src/routes/regulation.route.ts',
    './src/routes/monitoring.route.ts',
  ],
};

const swaggerSpec = swaggerJsdoc(swaggerOptions);

// ============ API ROUTES ============
app.use('/api-docs', swaggerUi.serve, swaggerUi.setup(swaggerSpec));

// Admin only (x-admin-key): uploading and listing documents, indexing, ingestion and the run log.
// Chat, search, the regulation library and alerts stay public.
app.use('/upload', requireAdminKey, uploadRouter);
app.use('/api', searchRoute);
app.use('/api/chat', chatRouter);
app.use('/api/admin/index', requireAdminKey, indexRouter);
app.use('/api/regulations', regulationRouter);
app.use('/api/alerts', alertRouter);
app.use('/api/admin/ingestion-runs', requireAdminKey, ingestionRunRouter);

app.get('/', (req, res) => {
  res.sendFile(path.join(process.cwd(), 'index.html'));
});

app.listen(port, () => {
  console.log(`Server running at http://localhost:${port}`);
  console.log(`📚 Swagger API Documentation: http://localhost:${port}/api-docs`);
});
