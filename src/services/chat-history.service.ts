import { prisma } from '../lib/prisma.ts';
import { Prisma } from '@prisma/client';

export const saveMessage = async (
    sessionId: number,
    role: 'user' | 'assistant',
    content: string,
    citations?: any,
    piiRedacted: boolean = false,
    confidenceScore?: number,
    userId?: string | number
) => {
    if (!sessionId || isNaN(sessionId)) {
        throw new Error(`Invalid sessionId: ${sessionId}`);
    }

    const sessionExists = await prisma.chatSession.findFirst({
        where: {
            id: sessionId,
            ...(userId ? { userId } : {})
        }
    });

    if (!sessionExists) {
        throw new Error(`ChatSession with ID ${sessionId} does not exist`);
    }

    const message = await prisma.chatMessage.create({
        data: {
            sessionId,
            role,
            content,
            citations: citations ? JSON.stringify(citations) : Prisma.JsonNull,
            piiRedacted,
            confidenceScore: confidenceScore || null
        }
    });
    return message;
};

export const getSessionMessages = async (sessionId: number, userId?: string | number) => {
    if (userId) {
        const sessionExists = await prisma.chatSession.findFirst({
            where: { id: sessionId, userId }
        });
        if (!sessionExists) {
            return [];
        }
    }

    const messages = await prisma.chatMessage.findMany({
        where: { sessionId },
        orderBy: { createdAt: 'asc' }
    });
    
    return messages.map(msg => ({
        role: msg.role,
        content: msg.content,
        citations: msg.citations ? JSON.parse(msg.citations as string) : null,
        confidenceScore: msg.confidenceScore,
        createdAt: msg.createdAt
    }));
};

export const createSession = async (firstMessage?: string, userId?: string | number) => {
    const session = await prisma.chatSession.create({
        data: {
            title: firstMessage 
                ? firstMessage.substring(0, 50) + (firstMessage.length > 50 ? '...' : '')
                : 'New Chat',
            ...(userId ? { userId } : {})
        }
    });
    return session;
};

export const getRecentSessions = async (limit: number = 10, userId?: string | number) => {
    const sessions = await prisma.chatSession.findMany({
        where: userId ? { userId } : undefined,
        orderBy: { updatedAt: 'desc' },
        take: limit,
        include: {
            messages: {
                orderBy: { createdAt: 'desc' },
                take: 1
            }
        }
    });
    return sessions;
};

export const getSessionWithMessages = async (sessionId: number, userId?: string | number) => {
    const session = await prisma.chatSession.findFirst({
        where: {
            id: sessionId,
            ...(userId ? { userId } : {})
        },
        include: {
            messages: {
                orderBy: { createdAt: 'asc' }
            }
        }
    });
    return session;
};
