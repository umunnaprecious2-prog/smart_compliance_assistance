import type { Request, Response, NextFunction } from 'express';
import { createHash, timingSafeEqual } from 'crypto';

// A short key is easy to guess; below this length the admin routes stay switched off.
const MIN_KEY_LENGTH = 16;

const hash = (value: string) => createHash('sha256').update(value, 'utf8').digest();

// Protects admin routes with the ADMIN_API_KEY sent in the "x-admin-key" header.
// Fails closed: if no key (or too short a key) is configured, admin routes are
// switched off rather than left open.
export const requireAdminKey = (req: Request, res: Response, next: NextFunction) => {
  const configured = process.env.ADMIN_API_KEY ?? '';
  if (configured.length < MIN_KEY_LENGTH) {
    return res.status(503).json({
      error: `Admin routes are switched off: set ADMIN_API_KEY in .env (at least ${MIN_KEY_LENGTH} characters).`,
    });
  }

  const provided = req.header('x-admin-key') ?? '';
  // Comparing fixed-length hashes in constant time avoids leaking the key through response timing.
  if (!timingSafeEqual(hash(provided), hash(configured))) {
    return res.status(401).json({ error: 'Missing or invalid admin key (x-admin-key header).' });
  }

  next();
};
