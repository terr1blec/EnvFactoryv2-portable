"""Locate malformed call tokens without changing the engine's sampled IDs."""

from bisect import bisect_left


def locate_malformed_token_spans(parser, tokenizer, gen_ids, gen_text: str, tools=None) -> list[tuple[int, int]]:
    """Return half-open original-token spans, or fail on uncertain alignment.

    This receives one assistant generation, never a transcript with tool
    observations. No decoding work is needed for ordinary valid generations.
    """
    eos = getattr(tokenizer, "eos_token", None)

    def strip_eos(text):
        return text.removesuffix(eos) if isinstance(eos, str) and eos else text

    # EOS ends generation; it is not part of an unfinished malformed call.
    spans = parser.malformed_call_spans(strip_eos(gen_text), tools)
    if not spans:
        return []

    def decode(ids):
        try:
            return tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        except TypeError:
            return tokenizer.decode(ids)

    decoded = decode(gen_ids)
    if strip_eos(decoded) != strip_eos(gen_text):
        raise ValueError("Cannot align malformed call spans to original generated tokens: decoded text differs.")

    verified = {0: 0, len(gen_ids): len(decoded)}

    def verified_length(count):
        if count not in verified:
            prefix = decode(gen_ids[:count])
            # A token can contain only part of a UTF-8 character. Such a prefix
            # decodes with replacement characters; do not count them as text.
            length = 0
            for expected, actual in zip(decoded, prefix):
                if expected != actual:
                    break
                length += 1
            verified[count] = length
        return verified[count]

    boundaries = range(len(gen_ids) + 1)
    result = []
    for start, end in spans:
        if not 0 <= start < end <= len(decoded):
            raise ValueError("Malformed call character span is outside the decoded generation.")
        left = bisect_left(boundaries, start + 1, key=verified_length) - 1
        right = bisect_left(boundaries, end, key=verified_length)
        if left < 0 or right > len(gen_ids) or left >= right:
            raise ValueError("Malformed call character span has no aligned generated tokens.")
        # A BPE token can straddle the call boundary (e.g. "><" between
        # functions). Leave that shared token under task supervision instead
        # of penalizing part of a valid call or preceding reasoning.
        before = decoded[verified_length(left):start]
        after = decoded[end:verified_length(right)]
        if before.strip():
            left += 1
        if after.strip():
            right -= 1
        if left >= right:
            raise ValueError("Malformed call has no complete tokens separate from unrelated assistant text.")
        if result and left < result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], right))
        else:
            result.append((left, right))
    return result
