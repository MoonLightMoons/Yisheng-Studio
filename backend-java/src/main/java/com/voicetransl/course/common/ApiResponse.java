package com.voicetransl.course.common;

public record ApiResponse<T>(String code, String message, T data,
        @com.fasterxml.jackson.annotation.JsonInclude(com.fasterxml.jackson.annotation.JsonInclude.Include.NON_NULL) Object details) {
    public ApiResponse(String code,String message,T data) {this(code,message,data,null);}
    public static <T> ApiResponse<T> success(T data) {
        return new ApiResponse<>("OK", "成功", data,null);
    }

    public static ApiResponse<Void> error(String code, String message) {
        return new ApiResponse<>(code, message, null,null);
    }
    public static ApiResponse<Void> error(String code,String message,Object details) {return new ApiResponse<>(code,message,null,details);}
}
