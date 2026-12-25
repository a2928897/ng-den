import { newPrefixedId } from './api';

describe('newPrefixedId', () => {
  it('creates Crockford ids used by comments and idempotency keys', () => {
    const commentId = newPrefixedId('cmt');
    const opId = newPrefixedId('op');
    expect(commentId).toMatch(/^cmt_[0-9A-HJKMNP-TV-Z]{26}$/);
    expect(opId).toMatch(/^op_[0-9A-HJKMNP-TV-Z]{26}$/);
  });
});
