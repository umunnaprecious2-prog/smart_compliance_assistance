import type { Request, Response, NextFunction } from 'express';
import { createHash, timingSafeEqual } from 'crypto';

const hash = (value: string) => createHash('sha256').update(value).digest();

// Protects admin routes with the ADMIN_API_KEY sent in the "x-admin-key" header.
// If no key is configured, admin routes are disabled rather than left open.
export const requireAdminKey = (req: Request, res: Response, next: NextFunction) => {
  const configured = process.env.ADMIN_API_KEY;
  if (!configured) {
    return res.status(503).json({ error: 'Admin endpoints are disabled: ADMIN_API_KEY is not configured.' });
  }

  const provided = req.header('x-admin-key');
  // Comparing fixed-length hashes in constant time avoids leaking the key through response timing.
  if (!provided || !timingSafeEqual(hash(provided), hash(configured))) {
    return res.status(401).json({ error: 'Invalid or missing admin key' });
  }

  next();
};
