#ifndef XV6IM_CTYPE_H
#define XV6IM_CTYPE_H
#ifdef __cplusplus
extern "C" {
#endif
int isalnum(int);
int isalpha(int);
int isdigit(int);
int isspace(int);
int isupper(int);
int islower(int);
int isxdigit(int);
int isprint(int);
int tolower(int);
int toupper(int);
#ifdef __cplusplus
}
#endif
#endif
