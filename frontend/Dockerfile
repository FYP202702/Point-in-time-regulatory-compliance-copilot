FROM node:18-alpine

WORKDIR /app

# Install dependencies
COPY package.json .
RUN npm install

# Copy application code
COPY . .

# Expose React port
EXPOSE 3000

# Start React dev server
CMD ["npm", "start"]