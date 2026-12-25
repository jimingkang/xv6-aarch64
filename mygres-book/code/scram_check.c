// The proof is the client key xor this signature, and the stored key is the
// hash of the client key.
if(hmac(signature, v.stored_key, message) < 0)
  return -1;
for(uint i = 0; i < 32; i++)
  proof[i] ^= signature[i];
ssh_sha256(key, proof, 32);
uint different = !known;
for(uint i = 0; i < 32; i++)
  different |= key[i] ^ v.stored_key[i];
if(different)
  return -1;
