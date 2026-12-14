FROM node:20-alpine

ARG NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL} \
    NODE_ENV=production \
    PORT=3000

WORKDIR /app/frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build && chown -R node:node /app/frontend

USER node

EXPOSE 3000
CMD ["npm", "run", "start"]
