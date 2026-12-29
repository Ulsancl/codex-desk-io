# x86-64 / SSE2, Microsoft x64 ABI. Pure data operations.
# No system calls, mutable globals or external dependencies.
.intel_syntax noprefix
.text
.p2align 4
.globl jarvis_sad
# void jarvis_sad(sample[1728], templates[count][1728], uint32 count, uint32 scores[])
# 36 x 48 single-channel images. Scores are exact L1 pixel distances.
jarvis_sad:
    test r8d,r8d
    jz .Ldone
.Lglyph:
    xor eax,eax
    pxor xmm0,xmm0
    pxor xmm1,xmm1
.Lchunk:
    movdqu xmm2,xmmword ptr [rcx+rax]
    movdqu xmm3,xmmword ptr [rdx+rax]
    movdqu xmm4,xmmword ptr [rcx+rax+16]
    movdqu xmm5,xmmword ptr [rdx+rax+16]
    psadbw xmm2,xmm3
    psadbw xmm4,xmm5
    paddq xmm0,xmm2
    paddq xmm1,xmm4
    add eax,32
    cmp eax,1728
    jb .Lchunk
    paddq xmm0,xmm1
    movdqa xmm2,xmm0
    psrldq xmm2,8
    paddq xmm0,xmm2
    movd dword ptr [r9],xmm0
    add rdx,1728
    add r9,4
    dec r8d
    jnz .Lglyph
.Ldone:
    ret

.p2align 4
.globl jarvis_contrast
# uint32 jarvis_contrast(bgrx[4*count], uint32 count)
# True iff range of at least one RGB channel exceeds 12. Ignore unused X.
jarvis_contrast:
    xor eax,eax
    test edx,edx
    jz .Lexit
    pcmpeqb xmm0,xmm0
    pxor xmm1,xmm1
    mov r8d,0x000c0c0c
    movd xmm4,r8d
    pshufd xmm4,xmm4,0
    mov r8d,0x00ffffff
    movd xmm5,r8d
    pshufd xmm5,xmm5,0
    pxor xmm3,xmm3
.Lread:
    cmp edx,4
    jb .Lscalar
    movdqu xmm2,xmmword ptr [rcx]
    add rcx,16
    sub edx,4
    jmp .Lmerge
.Lscalar:
    movd xmm2,dword ptr [rcx]
    pshufd xmm2,xmm2,0
    add rcx,4
    dec edx
.Lmerge:
    pminub xmm0,xmm2
    pmaxub xmm1,xmm2
    # Fold pixel lanes, then saturate the channel differences.
    pshufd xmm2,xmm0,0x4e
    pminub xmm0,xmm2
    pshufd xmm2,xmm1,0x4e
    pmaxub xmm1,xmm2
    pshufd xmm2,xmm0,0xb1
    pminub xmm0,xmm2
    pshufd xmm2,xmm1,0xb1
    pmaxub xmm1,xmm2
    movdqa xmm2,xmm1
    psubusb xmm2,xmm0
    psubusb xmm2,xmm4
    pand xmm2,xmm5
    pcmpeqb xmm2,xmm3
    pmovmskb r8d,xmm2
    cmp r8d,65535
    jne .Lfound
    test edx,edx
    jnz .Lread
.Lexit:
    ret
.Lfound:
    mov eax,1
    ret
