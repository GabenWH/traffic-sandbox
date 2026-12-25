#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

@interface RoadTick : NSObject
@property(strong) id<MTLCommandQueue> queue;
@property(strong) NSArray<id<MTLComputePipelineState>> *pipelines;
@property(strong) NSArray<id<MTLBuffer>> *buffers;
@property(nonatomic) const int32_t *parameters;
@end
@implementation RoadTick
@end

static char last_error[8192];
static void fail(NSString *message) {
    snprintf(last_error, sizeof(last_error), "%s", message.UTF8String);
}
const char *road_error(void) { return last_error; }

void *road_open(const char *source, const int32_t *parameters,
                const void *const *arrays, const size_t *lengths) {
    @autoreleasepool {
        NSArray<id<MTLDevice>> *devices = MTLCopyAllDevices();
        id<MTLDevice> device = MTLCreateSystemDefaultDevice() ?: devices.firstObject;
        fprintf(stderr, "Metal devices enumerated: %lu\n", (unsigned long)devices.count);
        if (!device) { fail(@"Metal device unavailable"); return NULL; }
        MTLCompileOptions *options = [MTLCompileOptions new];
        options.fastMathEnabled = NO;
        NSError *error = nil;
        id<MTLLibrary> library = [device newLibraryWithSource:@(source) options:options error:&error];
        if (!library) { fail(error.localizedDescription); return NULL; }
        RoadTick *run = [RoadTick new];
        NSMutableArray *pipelines = [NSMutableArray arrayWithCapacity:12];
        for (int pass=0;pass<12;pass++) {
            NSString *name = [NSString stringWithFormat:@"road_tick_%d",pass];
            id<MTLFunction> function = [library newFunctionWithName:name];
            if (!function) { fail(name); return NULL; }
            id<MTLComputePipelineState> pipeline = [device newComputePipelineStateWithFunction:function error:&error];
            if (!pipeline) { fail(error.localizedDescription); return NULL; }
            if (pipeline.maxTotalThreadsPerThreadgroup < 128) {
                fail(@"The Metal device cannot submit 128-thread groups"); return NULL;
            }
            [pipelines addObject:pipeline];
        }
        run.pipelines = pipelines;
        run.queue = [device newCommandQueue];
        if (!run.queue) { fail(@"Metal queue unavailable"); return NULL; }
        run.parameters = parameters;
        NSMutableArray *buffers = [NSMutableArray arrayWithCapacity:6];
        for (int i = 0; i < 6; ++i) {
            id<MTLBuffer> buffer = [device newBufferWithBytes:arrays[i] length:lengths[i]
                                                     options:MTLResourceStorageModeShared];
            if (!buffer) { fail(@"Could not allocate an input or scratch buffer"); return NULL; }
            [buffers addObject:buffer];
        }
        run.buffers = buffers;
        return (__bridge_retained void *)run;
    }
}
const char *road_device(void *handle) {
    RoadTick *run = (__bridge RoadTick *)handle;
    return run.queue.device.name.UTF8String;
}

int road_run(void *handle, double *timings, BOOL baseline) {
    @autoreleasepool {
        RoadTick *run = (__bridge RoadTick *)handle;
        double start = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) * 1e-9;
        id<MTLCommandBuffer> command = [run.queue commandBuffer];
        if (!command) { fail(@"Could not allocate a command buffer"); return -1; }
        int32_t params[10];
        memcpy(params, run.parameters, 9*sizeof(int32_t));
        NSUInteger na = params[6], n = params[1];
        NSUInteger original[] = {na,n,n,n,n,na,n,n,na,na,n,1};
        NSUInteger optimized[] = {MAX(MAX(na,256),(n+30)/31),n,n,n,0,0,0,n,n,n,n,1};
        NSUInteger *counts = baseline ? original : optimized;
        for (int i = 0; i < 12; ++i) {
            if (!counts[i]) continue;
            // The encoder boundary orders the dependent passes and their buffer writes.
            id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
            [encoder setComputePipelineState:run.pipelines[i]];
            for (NSUInteger j = 0; j < run.buffers.count; ++j)
                [encoder setBuffer:run.buffers[j] offset:0 atIndex:j];
            params[9] = i;
            [encoder setBytes:params length:sizeof(params) atIndex:6];
            [encoder dispatchThreadgroups:MTLSizeMake((counts[i]+127)/128,1,1)
                    threadsPerThreadgroup:MTLSizeMake(i == 11 ? 1 : 128,1,1)];
            [encoder endEncoding];
        }
        [command commit];
        double submitted = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) * 1e-9;
        [command waitUntilCompleted];
        if (command.status != MTLCommandBufferStatusCompleted) {
            fail(command.error.localizedDescription ?: @"Metal command did not complete");
            return -1;
        }
        timings[0] = submitted-start;
        timings[1] = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) * 1e-9-submitted;
        return 0;
    }
}
void road_read(void *handle, int index, void *out, size_t size) {
    RoadTick *run = (__bridge RoadTick *)handle;
    memcpy(out, run.buffers[index].contents, size);
}
void road_close(void *handle) {
    CFBridgingRelease(handle);
}

#ifdef STANDALONE_ROAD_TICK
static int read_exact(FILE *file, void *buffer, size_t count) {
    return fread(buffer, 1, count, file) == count;
}

int main(int argc, const char *argv[]) {
    if (argc != 6) return 2;
    @autoreleasepool {
        NSString *source = [NSString stringWithContentsOfFile:@(argv[1])
                                                       encoding:NSUTF8StringEncoding error:nil];
        FILE *in = fopen(argv[2], "rb");
        FILE *out = fopen(argv[3], "wb");
        size_t total = strtoul(argv[4], NULL, 10);
        int32_t params[9];
        size_t lengths[6];
        void *arrays[6];
        if (!source || !in || !out || !total ||
            !read_exact(in, params, sizeof(params)) ||
            !read_exact(in, lengths, sizeof(lengths))) return 2;
        for (int i = 0; i < 6; ++i) {
            arrays[i] = malloc(lengths[i]);
            if (!arrays[i] || !read_exact(in, arrays[i], lengths[i])) return 2;
        }
        fclose(in);
        void *run = road_open(source.UTF8String, params, (const void *const *)arrays, lengths);
        if (!run) { fprintf(stderr, "%s\n", road_error()); return 3; }
        const char *device = road_device(run);
        fprintf(stderr, "Metal compute device: %s\n", device);
        fwrite(device, 1, strlen(device) + 1, out);
        // With a viewer attached, filter the shared Metal output before IPC.
        // The camera mask is sent once. Each request advances exactly one tick.
        BOOL stream = strcmp(argv[5], "stream") == 0;
        uint8_t *mask = NULL;
        int32_t *visible = NULL;
        if (stream) {
            mask = malloc(params[0]);
            visible = malloc(sizeof(int32_t)*8*params[1]);
            if (!mask || !visible || !read_exact(stdin,mask,params[0])) return 6;
        }
        for (size_t tick = 0; tick < total; ++tick) {
            if (stream && fgetc(stdin)==EOF) return 6;
            double times[2];
            if (road_run(run, times, strcmp(argv[5], "baseline") == 0)) { fprintf(stderr, "%s\n", road_error()); return 4; }
            if (fwrite(times, sizeof(double), 2, out) != 2) return 5;
            if (stream) {
                RoadTick *state = (__bridge RoadTick *)run;
                const int32_t *cars = state.buffers[1].contents;
                const int32_t *routes = (const int32_t *)arrays[0] + params[2];
                int32_t count = 0;
                for (int slot=0; slot<params[1]; ++slot) {
                    const int32_t *car = cars+slot*12;
                    if (car[0]<0) continue;
                    int section = car[6]>=0 ? car[6] : routes[car[0]];
                    if (!mask[section]) continue;
                    int32_t *pose = visible+count++*8;
                    pose[0]=slot;
                    pose[1]=section;
                    pose[2]=car[1];
                    pose[3]=car[2];
                    pose[4]=car[8];
                    pose[5]=car[9];
                    // Match nextSection in tick.inc even on an alternate lane.
                    const int32_t *topo = arrays[0];
                    int ptr = car[0], canonical = routes[ptr];
                    pose[6]=car[4]; // movement still held for rear clearance
                    pose[7]=routes[ptr+1];
                    if (car[6]>=0 && topo[canonical*16+1]==0) {
                        int side = topo[canonical*16+10]==car[6] ? 0 : 1;
                        pose[7]=topo[params[5]+params[6]+ptr*2+side];
                        if (pose[7]==-2 && routes[ptr+1]<0) pose[7]=-1;
                    } else if (car[6]>=0) {
                        pose[7]=topo[section*16+2];
                    }
                }
                // Only stream the transit tail, never the entire city fleet.
                int buses = ((const int32_t *)arrays[4])[36];
                if (buses < 0 || buses > params[1]) return 6;
                if (buses && fwrite(cars+12*(params[1]-buses),12*sizeof(int32_t),buses,stdout)!=(size_t)buses) return 6;
                if (fwrite(&count, sizeof(count), 1, stdout)!=1 ||
                    fwrite(visible, 8*sizeof(int32_t), count, stdout)!=(size_t)count ||
                    fflush(stdout)) return 6;
            }
        }
        for (int i = 1; i < 6; ++i) {
            if (i == 2 || i == 3) continue;
            road_read(run, i, arrays[i], lengths[i]);
            if (fwrite(arrays[i], 1, lengths[i], out) != lengths[i]) return 5;
        }
        free(mask);
        free(visible);
        road_close(run);
        for (int i = 0; i < 6; ++i) free(arrays[i]);
        if (fclose(out)) return 5;
    }
    return 0;
}
#endif
