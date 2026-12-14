/* Bounded, in-memory decoding and bilinear normalization for PaddleOCR. */
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#define STBI_NO_FAILURE_STRINGS
#define STBI_MAX_DIMENSIONS (1 << 14)
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"
#include <math.h>

int giri_decode(const unsigned char *data, int n, unsigned char *dest, size_t bytes,
                int width, int height, int channels) {
    int w, h, c;
    if (width <= 0 || height <= 0 || (channels != 1 && channels != 3) ||
        bytes != (size_t)width*height*channels) return 0;
    unsigned char *decoded = stbi_load_from_memory(data, n, &w, &h, &c, 0);
    if (!decoded) return 0;
    int valid = w == width && h == height && c == channels;
    if (valid) memcpy(dest, decoded, bytes);
    stbi_image_free(decoded);
    return valid;
}

static double sample(double coord, int extent, int target) {
    double src = (coord + 0.5)*extent/target - 0.5;
    return fmin(fmax(src, 0), extent-1);
}

int giri_resize(const unsigned char *src, size_t bytes, int w, int h, int c,
                float *dest, size_t count, int width, int height, int stride,
                float *mean, float *std) {
    if ((c != 1 && c != 3) || w <= 0 || h <= 0 || bytes != (size_t)w*h*c ||
        width <= 0 || height <= 0 || stride < width ||
        count != (size_t)3*height*stride) return 0;
    for (int y = 0; y < height; y++) {
        double sy = sample(y, h, height);
        int top = (int)sy;
        int down = top+1 < h ? w*c : 0;
        double dy = sy - top;
        for (int x = 0; x < width; x++) {
            double sx = sample(x, w, width);
            int left = (int)sx;
            int right = left+1 < w ? c : 0;
            double dx = sx - left;
            for (int k = 0; k < 3; k++) {
                const unsigned char *p = src + ((size_t)top*w+left)*c + (c == 3 ? 2-k : 0);
                double a = p[0]*(1-dx) + p[right]*dx;
                double b = p[down]*(1-dx) + p[down+right]*dx;
                double v = (a*(1-dy)+b*dy)/255;
                dest[(k*height+y)*stride+x] = (float)((v-mean[k])/std[k]);
            }
        }
    }
    return 1;
}
