/* Deliberate heap out-of-bounds access.
 *
 * This file exists only to prove the AddressSanitizer build flags real
 * memory errors.  It is built into its own executable and expected to abort
 * with an ASan report; it is never linked into the production library.
 */

#include <stdlib.h>

__declspec(dllexport) int deliberate_overflow(void) {
    int *buffer = (int *)malloc(4 * sizeof(int));
    int value = buffer[7];
    free(buffer);
    return value;
}

int main(void) {
    return deliberate_overflow();
}
