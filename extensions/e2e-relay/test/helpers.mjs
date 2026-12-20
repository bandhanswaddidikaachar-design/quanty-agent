// Re-export helpers used by tests from the upstream extracted client handshake.
export {
  PROTOCOL_NAME,
  TRANSPORT_DIRECT,
  TRANSPORT_RELAY,
  NoiseError,
  computerAccept,
  encodePayload1,
  generateKeyPair,
  keyPairFromPrivate,
  newConn,
  phoneHello,
} from "../companion/src/e2e/noise.ts";
export { keyId } from "../companion/src/e2e/credentials.ts";
export const b64uKeyId = (key) => Buffer.from(key).toString("base64url");
