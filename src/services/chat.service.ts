import { getOpenAI } from "../lib/openai.ts";
import { semanticSearch, type SearchFilters } from "./search.service.ts";
import { redactPII, containsPII } from "../utils/pii-redactor.ts";
import { getSessionMessages } from "./chat-history.service.ts";
import { MODELS } from "../config/models.ts";


const generateFallbackResponse = async (question: string, chunks: any[]): Promise<string> => {
    if (!chunks || chunks.length === 0) {
        return "I cannot find relevant information in the documents to answer your question.";
    }

    const firstChunk = chunks[0];
    const content = firstChunk.content || "";
    let excerpt = content.substring(0, 200);

    if (await containsPII(excerpt)) {
        const redacted = await redactPII(excerpt);
        excerpt = redacted.redactedText;
    }

    return `Based on the available documents: ${excerpt}... [Note: This is a fallback response as the AI model is not available. Please refer to the source documents for complete information.]`;
};

export const calculateConfidence = (chunks: any[], question: string, piiRedacted: boolean): number => {
    if (!chunks || chunks.length === 0) return 0;

    const similarities = chunks.map(c => {
        return c.distance !== undefined ? Math.max(0, Math.min(1, 1 - c.distance)) : 0.4;
    });

    const avgSimilarity = similarities.reduce((sum, s) => sum + s, 0) / chunks.length;
    const qualityScore = avgSimilarity * 0.4;

    const relevantCount = similarities.filter(s => s > 0.15).length;
    const chunkRelevance = Math.min(relevantCount / 5, 1) * 0.3;

    const piiPenalty = piiRedacted ? -0.2 : 0;

    const questionLength = question.length;
    const clarityScore = (Math.min(questionLength / 50, 1)) * 0.1;

    const score = Math.max(0, Math.min(1, chunkRelevance + qualityScore + piiPenalty + clarityScore));

    console.log(`[Confidence] Total: ${score.toFixed(3)} (Relevance: ${chunkRelevance.toFixed(2)}, Quality: ${qualityScore.toFixed(2)}, PII: ${piiPenalty}, Clarity: ${clarityScore.toFixed(2)})`);

    return score;
};

export interface StreamMeta {
    piiRedacted: boolean;
    redactionSummary?: string;
}

// Redacts names and emails from the question and the retrieved excerpts before they reach the model.
const redactInputs = async (question: string, contextText: string) => {
    let piiRedacted = false;
    let emailCount = 0;
    let nameCount = 0;

    const redactIfNeeded = async (text: string): Promise<string> => {
        if (!(await containsPII(text))) return text;
        const result = await redactPII(text);
        piiRedacted = true;
        emailCount += result.detectedPII.filter(p => p.type === 'email').length;
        nameCount += result.detectedPII.filter(p => p.type === 'name').length;
        return result.redactedText;
    };

    const redactedQuestion = await redactIfNeeded(question);
    const redactedContext = await redactIfNeeded(contextText);

    const parts = [];
    if (emailCount > 0) parts.push(`${emailCount} email(s)`);
    if (nameCount > 0) parts.push(`${nameCount} name(s)`);

    return {
        question: redactedQuestion,
        contextText: redactedContext,
        piiRedacted,
        redactionSummary: piiRedacted ? parts.join(', ') : undefined,
    };
};

// Short, redacted excerpts of each retrieved chunk, returned to the user as sources.
// One retrieved chunk as it appears in the prompt, labeled with its document so the model
// can tell regulations and uploads apart.
const formatExcerpt = (c: any) => {
    const source = c.title || c.filename;
    const label = [source, c.jurisdiction].filter(Boolean).join(' | ');
    return `ID: ${c.id}${label ? `\nDocument: ${label}` : ''}\nContent: ${c.content}`;
};

export const buildCitations = async (chunks: any[]) =>
    Promise.all((chunks || []).map(async (c: any) => {
        let excerpt = c.content.substring(0, 100);
        if (await containsPII(excerpt)) {
            excerpt = (await redactPII(excerpt)).redactedText;
        }
        return {
            chunkId: c.id,
            documentId: c.documentId,
            title: c.title || c.filename || undefined,
            sourceUrl: c.sourceUrl || undefined,
            jurisdiction: c.jurisdiction || undefined,
            excerpt: excerpt + "...",
        };
    }));

export const generateAIResponse = async (question: string, sessionId?: number, filters: SearchFilters = {}) => {
    try {
        let conversationContext = '';
        if (sessionId) {
            const previousMessages = await getSessionMessages(sessionId);

            conversationContext = previousMessages
                .map((msg: { role: string; content: any; }) => `${msg.role === 'user' ? 'User' : 'Assistant'}: ${msg.content}`)
                .join('\n\n');
        }

        const relevantChunks: any = await semanticSearch(question, 5, filters);

        let contextText = relevantChunks && relevantChunks.length > 0
            ? relevantChunks.map(formatExcerpt).join("\n\n")
            : "No relevant document excerpts found.";

        const redaction = await redactInputs(question, contextText);
        const redactedQuestion = redaction.question;
        contextText = redaction.contextText;
        const { piiRedacted, redactionSummary } = redaction;

        const prompt = `
You are a specialized compliance assistant for a data protection and regulatory platform. 
Your ONLY purpose is to answer questions based on the provided document excerpts.

Rules:
1. If the answer is NOT explicitly contained within the excerpts below, you MUST say: "I cannot find this information in the document."
2. Do NOT use any outside knowledge, personal opinions, or general information (e.g., recipes, general history, etc.).
3. Always include a citation in brackets like [Source: chunk ID].
4. If the question is about a person or entity mentioned in the conversation history, link it to the excerpts if possible.

${conversationContext ? `CONVERSATION HISTORY:\n${conversationContext}\n\n` : ''}

EXCERPTS:
${contextText}

QUESTION: ${redactedQuestion}

ANSWER:
`;

        // Prompts contain document text and user questions; only log them when explicitly enabled.
        if (process.env.LOG_PROMPTS === "true") {
            console.log("--- CONSTRUCTED PROMPT ---");
            console.log(prompt);
        }

        const confidenceScore = calculateConfidence(relevantChunks, redactedQuestion, piiRedacted);

        let responseText: string;
        try {
            const completion = await getOpenAI().chat.completions.create(
                {
                    model: MODELS.GENERATIVE,
                    messages: [{ role: "user", content: prompt }],
                },
                { timeout: 30000 }
            );
            responseText = completion.choices[0]?.message?.content ?? "";
            if (!responseText) {
                throw new Error("OpenAI returned an empty response");
            }
        } catch (apiError) {
            console.error("API Error (full details):", apiError);
            console.warn("Falling back to document excerpt response.");

            if (confidenceScore < 0.45) {
                responseText = "I cannot find any information in the documents related to your question. (AI is currently unavailable, and document relevance is low).";
            } else {
                responseText = await generateFallbackResponse(question, relevantChunks);
            }
        }

        return {
            answer: responseText,
            citations: await buildCitations(relevantChunks),
            piiRedacted,
            redactionSummary,
            confidenceScore
        };
    } catch (error) {
        console.error("Chat Service Error:", error);
        throw error;
    }
};

export const generateAIResponseStream = async function* (
    question: string,
    sessionId: number,
    chunks: any[],
    history: any[],
    documentId?: number,
    meta: StreamMeta = { piiRedacted: false }
): AsyncGenerator<string> {
    try {
        let conversationContext = '';
        if (history && history.length > 0) {
            conversationContext = history
                .map((msg: any) => `${msg.role === 'user' ? 'User' : 'Assistant'}: ${msg.content}`)
                .join('\n\n');
        }

        let contextText = chunks && chunks.length > 0
            ? chunks.map(formatExcerpt).join("\n\n")
            : "No relevant document excerpts found.";

        const redaction = await redactInputs(question, contextText);
        question = redaction.question;
        contextText = redaction.contextText;
        const piiRedacted = redaction.piiRedacted;
        // Report back to the caller, which sends it to the client after the stream ends.
        meta.piiRedacted = redaction.piiRedacted;
        meta.redactionSummary = redaction.redactionSummary;

        const prompt = `
You are a specialized compliance assistant. Answer using ONLY the provided excerpts.
If the answer is not in the excerpts, say: "I cannot find this in the document."

${conversationContext ? `CONVERSATION HISTORY:\n${conversationContext}\n\n` : ''}

EXCERPTS:
${contextText}

QUESTION: ${question}

ANSWER:
`;

        let yieldedAny = false;
        try {
            const stream = await getOpenAI().chat.completions.create(
                {
                    model: MODELS.GENERATIVE,
                    messages: [{ role: "user", content: prompt }],
                    stream: true,
                },
                { timeout: 30000 }
            );

            for await (const part of stream) {
                const text = part.choices[0]?.delta?.content;
                if (text) {
                    yieldedAny = true;
                    yield text;
                }
            }
        } catch (error) {
            console.warn("Stream generation error (using fallback):", (error as any).message);

            // If part of the answer was already streamed, don't append excerpts to it.
            if (yieldedAny) {
                yield "\n\n[The response was interrupted. Please try again.]";
                return;
            }

            const confidence = calculateConfidence(chunks, question, piiRedacted);
            if (confidence < 0.3) {
                yield "I cannot find relevant information in the documents to answer your question.";
            } else {
                for (const chunk of chunks) {
                    let text = chunk.content.substring(0, 200);
                    if (await containsPII(text)) {
                        const redacted = await redactPII(text);
                        text = redacted.redactedText;
                    }
                    yield text;
                    yield "\n\n";
                }
            }
        }
    } catch (error) {
        console.error("Stream Service Error:", error);
        yield `Error: ${(error as any).message}`;
    }
};
