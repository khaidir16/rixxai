/**
 * Incremental parser for a server-sent event stream.
 * @param {(event: string, data: string) => void} onEvent
 * @returns {{ feed: (text: string) => void }}
 */
export function createSseParser(onEvent) {
  let buffer = '';
  return {
    feed(text) {
      buffer += text.replace(/\r\n/g, '\n');
      let boundary = buffer.indexOf('\n\n');
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        let event = 'message';
        const data = [];
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) event = line.slice(6).trim();
          else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
        }
        if (data.length > 0) onEvent(event, data.join('\n'));
        boundary = buffer.indexOf('\n\n');
      }
    },
  };
}
