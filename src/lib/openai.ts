import OpenAI from "openai";

let client: OpenAI | null = null;

export const hasOpenAIKey = (): boolean => Boolean(process.env.OPENAI_API_KEY);

// Lazily created so the key is read after dotenv has loaded.
export const getOpenAI = (): OpenAI => {
    if (!process.env.OPENAI_API_KEY) {
        throw new Error("OPENAI_API_KEY is not configured");
    }
    if (!client) {
        client = new OpenAI({
            apiKey: process.env.OPENAI_API_KEY,
            maxRetries: 1,
        });
    }
    return client;
};
