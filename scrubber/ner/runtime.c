/* Minimal POSIX bridge to the pinned ONNX Runtime C API. Never log input or provider messages. */
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "onnxruntime_c_api.h"

typedef struct {
    const OrtApi *api;
    OrtEnv *env;
    OrtSession *session;
    OrtMemoryInfo *memory;
    void *library;
} Engine;

static void quiet(void *p, OrtLoggingLevel level, const char *category, const char *id,
                  const char *location, const char *message) {}

void giri_close(Engine *e) {
    if (!e) return;
    if (e->session) e->api->ReleaseSession(e->session);
    if (e->memory) e->api->ReleaseMemoryInfo(e->memory);
    if (e->env) e->api->ReleaseEnv(e->env);
    if (e->library) dlclose(e->library);
    free(e);
}

#define CHECK(call) do { OrtStatus *error = api->call; if (error) { \
    api->ReleaseStatus(error); goto failed; } } while(0)

Engine *giri_open(const char *runtime, const char *path, int cuda) {
    Engine *e = calloc(1, sizeof(*e));
    if (!e) return NULL;
    OrtSessionOptions *options = NULL;
    OrtCUDAProviderOptionsV2 *gpu = NULL;
    e->library = dlopen(runtime, RTLD_NOW | RTLD_LOCAL);
    if (!e->library) goto failed;
    const OrtApiBase *(*get_api)(void) = dlsym(e->library, "OrtGetApiBase");
    if (!get_api) goto failed;
    const OrtApi *api = e->api = get_api()->GetApi(ORT_API_VERSION);
    if (!api) goto failed;
    CHECK(CreateEnvWithCustomLogger(quiet, NULL, ORT_LOGGING_LEVEL_FATAL, "giri", &e->env));
    CHECK(DisableTelemetryEvents(e->env));
    CHECK(CreateSessionOptions(&options));
    CHECK(SetIntraOpNumThreads(options, 2));
    CHECK(SetInterOpNumThreads(options, 1));
    CHECK(SetDeterministicCompute(options, 1));
    CHECK(AddSessionConfigEntry(options,"session.intra_op.allow_spinning","0"));
    if (cuda) {
        CHECK(CreateCUDAProviderOptions(&gpu));
        CHECK(SessionOptionsAppendExecutionProvider_CUDA_V2(options, gpu));
        api->ReleaseCUDAProviderOptions(gpu);
        gpu = NULL;
    }
    CHECK(CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &e->memory));
    CHECK(CreateSession(e->env, path, options, &e->session));
    api->ReleaseSessionOptions(options);
    return e;
failed:
    if (gpu) e->api->ReleaseCUDAProviderOptions(gpu);
    if (options) e->api->ReleaseSessionOptions(options);
    giri_close(e);
    return NULL;
}

typedef struct {
    const char *name;
    void *data;
    size_t bytes;
    int64_t shape[3];
    size_t rank;
    int boolean;
} Tensor;

int giri_run(Engine *e, Tensor *tensors, size_t count, float *output, size_t length) {
    if (!e || count > 6 || count < 2) return 0;
    const OrtApi *api = e->api;
    OrtValue *inputs[6] = {NULL};
    const char *names[6];
    const char *outname = "logits";
    OrtTensorTypeAndShapeInfo *info = NULL;
    OrtValue *result = NULL;
    int ok = 0;
    for (size_t i=0; i<count; i++) {
        Tensor *t = tensors+i;
        if (t->rank > 3) goto failed;
        names[i] = t->name;
        CHECK(CreateTensorWithDataAsOrtValue(e->memory, t->data, t->bytes, t->shape, t->rank,
              t->boolean ? ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL : ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64,
              &inputs[i]));
    }
    CHECK(Run(e->session, NULL, names, (const OrtValue *const *)inputs, count,
              &outname, 1, &result));
    CHECK(GetTensorTypeAndShape(result, &info));
    size_t actual;
    ONNXTensorElementDataType dtype;
    CHECK(GetTensorShapeElementCount(info, &actual));
    CHECK(GetTensorElementType(info, &dtype));
    if (dtype != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT || actual != length) goto failed;
    void *values;
    CHECK(GetTensorMutableData(result, &values));
    memcpy(output, values, sizeof(float) * length);
    ok = 1;
failed:
    if (info) api->ReleaseTensorTypeAndShapeInfo(info);
    if (result) api->ReleaseValue(result);
    for (size_t i=0; i<count; i++) if (inputs[i]) api->ReleaseValue(inputs[i]);
    return ok;
}

/* Publisher OCR graphs have one NCHW input and one dynamic output. The caller
   bounds the output allocation and checks its complete shape before decoding. */
int giri_vision(Engine *e, float *input, size_t size, int h, int w,
                float *out, size_t capacity, int64_t *shape, size_t rank) {
    if (!e || !input || !out || !shape || h < 1 || w < 1 ||
        size != (size_t)h*w*3 || (rank != 3 && rank != 4)) return 0;
    const OrtApi *api = e->api;
    OrtAllocator *allocator = NULL;
    OrtValue *tensor = NULL, *result = NULL;
    OrtTensorTypeAndShapeInfo *info = NULL;
    char *name = NULL, *output = NULL;
    int64_t dims[] = {1, 3, h, w};
    int ok = 0;
    size_t count;
    CHECK(GetAllocatorWithDefaultOptions(&allocator));
    CHECK(SessionGetInputCount(e->session, &count));
    if (count != 1) goto failed;
    CHECK(SessionGetOutputCount(e->session, &count));
    if (count != 1) goto failed;
    CHECK(SessionGetInputName(e->session, 0, allocator, &name));
    CHECK(SessionGetOutputName(e->session, 0, allocator, &output));
    CHECK(CreateTensorWithDataAsOrtValue(e->memory, input, size*sizeof(float),
          dims, 4, ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &tensor));
    const char *src = name, *dst = output;
    CHECK(Run(e->session, NULL, &src, (const OrtValue *const *)&tensor,
              1, &dst, 1, &result));
    CHECK(GetTensorTypeAndShape(result, &info));
    ONNXTensorElementDataType dtype;
    CHECK(GetTensorElementType(info, &dtype));
    if (dtype != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT) goto failed;
    CHECK(GetDimensionsCount(info, &count));
    if (count != rank) goto failed;
    CHECK(GetDimensions(info, shape, rank));
    CHECK(GetTensorShapeElementCount(info, &count));
    if (!count || count > capacity) goto failed;
    void *data = NULL;
    CHECK(GetTensorMutableData(result, &data));
    memcpy(out, data, count*sizeof(float));
    ok = 1;
failed:
    if (info) api->ReleaseTensorTypeAndShapeInfo(info);
    if (tensor) api->ReleaseValue(tensor);
    if (result) api->ReleaseValue(result);
    if (name) allocator->Free(allocator, name);
    if (output) allocator->Free(allocator, output);
    return ok;
}
