/** Vector search over document chunks that live in the browser. */

/**
 * Decode base64 of little-endian float32 values.
 * @param {string} encoded
 * @returns {Float32Array}
 */
export function decodeVector(encoded) {
  const binary = atob(encoded);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return new Float32Array(bytes.buffer);
}

/**
 * Pack one vector per chunk into a single flat array.
 * @param {string[]} encodedVectors
 * @param {number} dim
 * @returns {Float32Array}
 */
export function packVectors(encodedVectors, dim) {
  const packed = new Float32Array(encodedVectors.length * dim);
  encodedVectors.forEach((encoded, row) => {
    const vector = decodeVector(encoded);
    if (vector.length !== dim) throw new Error('Ukuran vektor dokumen tidak seragam');
    packed.set(vector, row * dim);
  });
  return packed;
}

/**
 * @typedef {{ id: string, name: string, dim: number, chunks: string[], vectors: Float32Array }} SearchableDocument
 * @typedef {{ source: string, text: string, score: number }} Match
 */

/**
 * Rank chunks by cosine similarity. Vectors are unit length, so the dot
 * product is the cosine.
 * @param {Float32Array} query
 * @param {SearchableDocument[]} documents
 * @param {number} limit
 * @returns {Match[]}
 */
export function searchChunks(query, documents, limit) {
  /** @type {Match[]} */
  const matches = [];
  for (const document of documents) {
    if (document.dim !== query.length) continue;
    for (let row = 0; row < document.chunks.length; row += 1) {
      let score = 0;
      const start = row * document.dim;
      for (let index = 0; index < document.dim; index += 1) {
        score += query[index] * document.vectors[start + index];
      }
      matches.push({ source: document.name, text: document.chunks[row], score });
    }
  }
  return matches.sort((a, b) => b.score - a.score).slice(0, limit);
}
